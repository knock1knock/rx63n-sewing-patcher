# How it works

This document explains the patches and tooling in my own words. It contains **no firmware code**; the few
addresses and values listed are the facts the patcher needs in order to find the right bytes in your own copy of
`OP314057A` (v00057). If your stock file does not match the expected SHA-256, the patcher refuses to run.

> [!NOTE]
> Verified in both the RX63N emulator test suite and **tested on a real variant-A machine (`OP314057A`)** (see [Limitations](#limitations)).

---

## 1. The `.lof` file format

A `.lof` is a text file:

1. Line 1: an ASCII header with the firmware name/version.
2. Motorola **S-records** (`S0` header, many `S3` data records with 32-bit addresses, `S7` entry point).

The MCU is a Renesas RX63N with 2 MiB flash mapped at `0xFFE00000–0xFFFFFFFF`. `tools/lof_tool.py`:

- `unpack`: turns all `S3` records into a flat 2 MiB image (unused bytes are `0xFF`).
- `repack`: writes a modified image back into S-records, using the stock `.lof` as template.
- `verify`: checks the S-record checksums and counts.

**Protected area:** everything from `0xFFFDC000` to the end of flash holds the USB bootloader and the MCU
option-setting memory (endianness, ID code). The tools refuse to emit a file if any byte there differs from the
template. This is what keeps a bad patch from locking you out of the USB recovery path.

---

## 2. Patch 1 – Option A Shaped Smooth-Jump (data only)

### Background
The X and Y carriage of the embroidery unit are driven by stepper motors **without position feedback**. If a
stepper loses steps (heavy fabric, drag, too steep a ramp), the machine does not notice and the design drifts.

For every move the firmware picks a timer value per step. A **lookup table** defines the speed ramp: the first
entries are slow (long timer period), later entries faster (short period). Short moves use Table B, long moves
(jumps, roughly > 4.5 mm) use Table A (`14` entries, `k = 0..13`). Table A reaches a high step rate after only
13 steps, with stock acceleration spiking from ~257 to ~954 ksteps/s².

Importantly, disassembly of `isr_mtu2_embroidery_x_stepper` (`0xFFEB0B2F` / `0xFFEB0EDF`) and
`isr_mtu3_embroidery_y_stepper` (`0xFFEB14E8` / `0xFFEB1958`) shows that the stock deceleration phase (`uVar2 == 1`)
steps `[T12 .. T2]` and skips `T1` straight to `T0`, resulting in an asymmetric `T2 -> T0` braking jump.

### What changes
Table A exists once for X (`16-bit` ramp elements) and once for Y (`32-bit` ramp elements).
The timer clock is `PCLKA/4 = 12 MHz` with compare-match auto-clear (`CCLR = 001`), so a reload value `T_k` gives
step rate `f_k = 12,000,000 / (T_k + 1)`.

Using **Option A** (`--ramp-power 1.25`), the stock stepper ISRs remain 100% untouched while shaping the frequency
curve so both the initial launch (`T0 -> T1`) and asymmetric ISR braking (`T2 -> T0`) stay strictly below stock
limits:

```text
f_k   = sqrt(f_start^2 + (f_max^2 - f_start^2) * (k / 13)^1.25)    for k = 0..13
T_k   = round(12_000_000 / f_k) - 1
hold  = T_0
start = 2 * (T_0 + 1) - 1
```

Real-ISR 10 mm move trace (`1 start + 14 accel[0..13] + 373 cruise + 12 decel[T12..T2, T0] + 1 hold = 400 steps`):

| Preset | `f_0` → `f_13` | `df_0` (`T0->T1`) | `T2->T0` braking | `a_max` | 10 mm real-ISR |
|---|---|---|---|---|---|
| Stock | 950 → 4077 Hz | +240.2 Hz (257.2k) | −480.4 Hz (572.0k) | 954.2k/s² | 107.00 ms |
| `--preset default` (`p=1.25`) | 820 → 2965 Hz | +180.7 Hz (164.5k) | −386.1 Hz (391.2k) | 387.3k/s² | 144.63 ms |
| `--preset conservative` (`p=1.25`) | 820 → 2600 Hz | +138.6 Hz (123.3k) | −302.0 Hz (293.3k) | 290.4k/s² | 163.68 ms |

### Nonlinear main-motor speed tiers & `idx[0]` audit
Because Table A jumps and continuous long stitches (`4.5–12.7 mm`) share Table A while the main needle motor runs
concurrently, slowing Table A without adjusting main-motor speed tiers risks entering the needle-down stroke too early.
The 12-byte embroidery speed tier table (`0xFFE49A2F..0xFFE49A3A`) is therefore scaled using the firmware's exact
PID tables (`tier < 8` period PID at `0xFFE02580`, `tier >= 8` pulse PID at `0xFFE0254F`):

- `--preset default` (`2965 Hz`): `[4, 5, 8, 9, 11, 13, 20, 23, 25, 27, 30, 35]` (min PID margin `1.047x`; `idx[0]=4` floor margin @12.7mm `1.204x`)
- `--preset conservative` (`2600 Hz`): `[3, 4, 7, 8, 10, 11, 20, 23, 25, 27, 30, 35]` (min PID margin `1.033x`; `idx[0]=3` floor margin @12.7mm `1.214x`)

Exhaustive ROM audit confirms `sys_fs_ffe9a062` and `emb_vp3_ffe9d676` never select `idx[0]`, and callers of
`sys_fs_ffe99f06` / `emb_vp3_ffea26f4` discard the hardcoded `5` return; `idx[0]` is still verified < `idx[1]` and
within the `12.7 mm` needle window. Short-stitch Table B tiers (`idx[6..11] = [20, 23, 25, 27, 30, 35]`) stay 100%
stock, and the hardcoded runtime literals `{8, 11, 20}` are preserved and asserted at build time.

---

## 3. Patch 2 (Plan A) – Re-Home, Auto-Rewind & 0.1 mm Micro-Nudge (overlay + key-table gates)

### Goal
After a snag you want to re-reference the carriage **without losing** the loaded design, its offset/rotation/scale
and the current stitch number, optionally rewind a few stitches to lock the thread cleanly over existing stitches, and nudge the alignment in `0.1 mm` steps before resuming. Stock firmware only homes at startup (and resets the design state), and fatal startup error popups trigger an MCU software reset.

### Where the code lives
- Plan A, Plan B, Candidate 7, Candidate 5, and Candidate 8 (`fast_reverse`) are assembled together in a single dynamic `RxAsm(0xFFF90000)` pass inside unused `0xFF` flash (`5,068` bytes `0xFFF90000..0xFFF913CB` in default `2965`; `4,747` bytes `0xFFF90000..0xFFF9128A` with `--tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock`). The patcher verifies this region is blank `0xFF` and strictly below `0xFFFDC000`.
- `35` 4-byte **function pointers** in ROM key-dispatch tables are redirected (`32` Plan A + `3` Candidates 5/7):
  - `0xFFE4B194`: Embroidery Settings `alt.` (`K18`) -> Re-Home & Resume overlay.
  - `0xFFE4B1A8`: Embroidery Settings `Mem ->` (`K23`) -> Candidate 7 Discrete Corner-Pause Positioning.
  - `0xFFE4B190` & `0xFFE0323C`: Embroidery Settings `i` (`K17`) & Sewing Settings `mode=4` `i` (`K17`) -> Candidate 5 3-Page Diagnostic LCD Overlay.
  - `28` pointers across `scr=0x1c / 0x1d / 0x1e` -> small trampolines checking `(DAT_00012b68 & 7) == 0` so Stitch `+/-`, Color `+/-`, Mirror `X/Y`, D-pad, Baste, and Trace `CW/CCW` cannot physically move an unhomed carriage during homing-fault lockout (`0` stack overhead).
  - `3` pointers for `Set` (`K19` on `scr=0x1c / 0x1d / 0x1e`) -> safe entry to Embroidery Settings (`scr=0x01`) while locked out without invoking the stock `Y` frame sensor scan.

### Flow, Auto-Rewind & Micro-Nudge
```text
Set  → alt.                      (only while NOT stitching, otherwise error beep)
  screen 1: "RE-HOME & RESUME / 1.Remove hoop (keep fabric in!) / 2.Raise needle/foot"
     SET (any non-OK key) → cancel safely, return to main embroidery screen
     OK                   ↓
  screen 2: "HOMING CARRIAGE... Please wait..."
     save callee-saved R6–R13 (PUSHM R6-R13 / POPM R6-R13)
     apply_lockout() immediately (DAT_00012b5c &= ~4, DAT_00013010 &= ~2, DAT_00013009 |= 2)
     clear the three homing-status bytes (0x12B66..68, keeping design/stitch state)
     1) XY optical home          → on error: non-resetting "XY HOMING ERROR" + full lockout
     2) offset / hoop bounds X   → on error: non-resetting "BOUNDS HOME ERROR" + full lockout
     3) Y frame sensor scan      → on error: "FRAME SENSOR ERROR" with OK=Retry / SET=Abort (+ lockout)
  if no design loaded (DAT_000101f0 & 1 == 0):
     show "No design loaded. / Press OK to exit.", keep DAT_00012b5c bit 2 locked,
     restore valid-hoop bit (0x13010 |= 2 if bit 0 set), redraw scr=0x1c and return
  screen 3: "RE-HOME COMPLETE! / Re-attach hoop now. / Rewind: 08 st (-/+) / OK=Go  -/+=Rewind"
     K13 (Stitch-) / K14 (Stitch+) adjust rewind N in 0..10 (default --rewind-stitches 8)
     OK:
       1) require Needle TDC UP (PORTD_PIDR bit 6 == 1), else error beep & stay on screen 3
       2) restore valid-hoop (0x13010 |= 2 if detected), clear move flags (keeping 0x12B5C bit 2 = 0!)
       3) call emb_ui_ffeb2b1e(0) to return smoothly to paused stitch coordinate:
          - checks defined 0/1 return value in R1; if R1 == 0, re-applies full lockout,
            clears non-blocking popup flag DAT_000020b9 = 0, beeps, and redraws
            RE-HOME COMPLETE! cleanly over any 0x21/0x22 popup without unlocking DAT_00012b5c
       4) enable DAT_00012b5c |= 4, then loop emb_vp3_ffe9c823(0) up to N times
          (stops immediately if DAT_000101f1 & 0x20 USB error, 0x11DA0 == 0, or 0x11DC2 <= 1;
           works identically for both built-in ROM and USB .vp3 streams)
  screen 4: "MICRO-NUDGE (0.1mm) / X R0.3  Y U0.2 / Arrows=0.1mm / OK=Resume SET=Undo"
     D-pad step (stock polarity Left dx=+1, Right dx=-1, Up dy=+1, Down dy=-1;
     LCD shows explicit L/R & U/D magnitudes or "0.0" at zero):
       1) require Needle TDC UP (PORTD_PIDR bit 6 == 1), else error beep (no motion)
       2) clamp accumulated accX/accY within +-50 (+-5.0 mm)
       3) check physical carriage limits (-2 - max_raw .. 2 - min_raw) and live design-in-hoop
          bounds via stock emb_ui_ffeab925(0/1); revert offsets & beep if out of bounds
       4) call sync_emb_move (emb_ui_ffeb0016(dx, dy, 4) + bounded 0x02000000-iter wait on
          (0x12B65 & 1)==0 and (0x12B80 & 1)==0, ~4.2-6.3 s at 96 MHz ICLK to comfortably
          cover 5.0 mm undo moves; during Micro-Nudge DAT_00011dbc & 0x20 is always 0):
          if timeout expires -> de-energize steppers (emb_ui_ffeb1029), revert speculative
          DAT_0001300c/e, latch fault & abort cleanly with full lockout
     SET:
       require Needle TDC UP if accX/accY != 0, then revert accX/accY on DAT_0001300c/e & carriage
       via sync_emb_move (preserving the stitch rewind) → emb_vp3_ffe9bb48() → redraw scr=0x1c
     OK:
       commit nudged offsets → emb_vp3_ffe9bb48() (arms Plan B tie-in) → redraw scr=0x1c
```

On any aborted homing step, `apply_lockout()` disables Start/Stop & Foot Pedal, clears hoop-valid bit (`0x13010`),
blocks Current Position fallback (`0x13009`), stops/de-energizes steppers, and preserves the loaded design and stitch
counter. `Set -> alt.` remains safely reachable so the operator can clear any obstruction and complete Re-Home.

---

## 4. Patch 3 (Plan B) – Automatic Tie-In Speed Cap (2 optional ROM hooks)

### Goal & Design
Starts cleanly after color changes, `-0x80 0x01` long jumps, and Re-Home / Start/Stop resume by capping stitch motor speed for the first `N` (`5..10`, default `--tiein-stitches 8`) stitches at `--tiein-tier` (default `8`) without ever altering slow long-stitch tiers or manual speed-slider limits. Passing `--tiein-stitches 0` omits Plan B completely (**0 stock code bytes overwritten**).

### Mechanism
Because `_INITSCT` (`C$BSEC`/`C$DSEC`) initializes BSS/DATA only up to `0x0001D33C`, raw SRAM at `0x0001E800` is uninitialized on real hardware power-on. Plan B stores a **32-bit magic-tagged state** in `0x0001E800..03` (`0x54494501` = armed `"TIE\x01"`, `0x54494502` = active `"TIE\x02"`, `0` = idle) so arbitrary power-on garbage never activates a false clamp:

1. **Hook 1 (`0xFFE9BB48`)**: Replaces the 6-byte `MOV.L #0x11DDD, R14` prologue of `emb_vp3_ffe9bb48` with `BRA.A tiein_arm_hook; NOP; NOP` (after verifying 0 ROM branches/pointers target `0xFFE9BB49..4D`).
   - `tiein_arm_hook` uses **`R14` only** (`0` stack bytes; `[SP]` intact), checks `[SP] != 0xFFE9BDAC` so the normal stitch-10 lookahead caller (`0xFFE9BDA9`) never re-arms mid-block, writes `0x0001E800 = 0x54494501` (`TIEIN_MAGIC_ARMED`), executes `MOV.L #0x11DDD, R14`, and branches back to `0xFFE9BB4E`.
2. **Hook 2 (`0xFFE9BC25`)**: Replaces the 4-byte `BSR.A emb_ui_ffea84fa` call inside `emb_vp3_ffe9bb74` with `BSR.A tiein_clamp_hook`.
   - Implements a fail-closed **32-bit magic state machine** in `0x0001E800`:
     - `0x54494501` (armed) -> write `0x54494502` (`TIEIN_MAGIC_ACTIVE`), pre-load `DAT_00011ddd = 10 - N` so stock lookahead restores cruise speed right after stitch `N`, and clamp `R1 = min(R1, CAP_TIER)` before `emb_ui_ffea84fa`.
     - `0x54494502` (active window) -> if `DAT_00011ddd != 0`, still clamp `R1 <= CAP_TIER` (preventing mid-window lookahead triggers at `DAT_00011dbd & 0x10` during Stitches `2..N` from raising speed above `CAP_TIER`); once `DAT_00011ddd == 0`, clear `0x0001E800 = 0` and pass the restored cruise tier unclamped.
     - Any other value (including `0`, `0x01`, `0x02`, `0xA5`, `0xFF`, `0x54494500`, `0x54494503`) -> write `0x0001E800 = 0` and jump straight to `emb_ui_ffea84fa` unclamped.
3. **Speed slider & Start/Stop behavior**:
   - `sew_periodic_housekeeping` (`0xFFE739FF`) continuously enforces `if slider < target: target = slider`, so capping `emb_ui_ffea84fa` never overrides a slower front-panel slider setting, and `min(R1, CAP_TIER)` never speeds up slower long stitches (e.g., tiers `4` or `5`).
   - **Intentional Start/Stop & Auto-Stop behavior**: Any operator pause/resume (`Start/Stop`) calls `emb_vp3_ffe9bb48()` (including resuming after the stitch-7/10 Auto-Stop for Cut), which intentionally re-arms the `N`-stitch tie-in speed cap as an extra safeguard on thread restart.

### Verification notes
All features were verified in the RX63N emulator across all four production builds (`2965`, `2600`, `2965_NoCodeHooks`, `2600_NoCodeHooks`) plus `--reverse-debounce fast_reverse`/`global3`:
- Unstubbed (`MTU2`/`MTU4` compare-match ISR) 10 mm moves on X and Y verified exact `start`, `accel[0..13]`, `373` cruise steps, asymmetric `decel[T12..T2,T0]`, `hold`, and final microstep positions, plus `emb_ui_ffea84fa` across all 12 speed tiers (`{8, 11, 20}` included).
- All `31/31` unlocked key-table pass-through paths (`SP` balance + `R6–R13` canaries), locked-out `K19` Set cancel, all `15` locked controls (including Foot Pedal, Cut, Center, Origin, Trace, Stitch/Color/Mirror/D-pad/Baste/Start/Stop), and all `9` Re-Home/Rewind/Micro-Nudge paths passed cleanly — including no-design guard, `RE-HOME COMPLETE!` OK needle-down gating & `emb_ui_ffeb2b1e(0)==0` `0x20B9` cleanup/re-lock, `N=0` & `N=8` real built-in VP3 rewind, color-block boundary clamp, real virtual-USB FatFs stream (`disk_status`/`disk_read`) + 8-byte `-0x80 0x02` long-jump rewind + post-rewind forward stitch, Needle-Down D-pad/`SET` rejection, pixel-exact `X R0.3  Y U0.2` LCD rendering, `SET` undo, 4-wall 3-tap hoop clamp (`K28`/`K30`/`K31`/`K29`) & soft `±50` clamps, unstubbed real-ISR `addrEmbMove=0` carriage motion, `0x02000000` `sync_emb_move` timeout rollback, and `0x101F1 & 0x20` USB rewind abort.
- Plan B verified cold-boot SRAM garbage patterns (`0x01`, `0x02`, `0xA5`, `0xFF`, `0x54494500`, `0x54494503`) clearing cleanly and passing through unclamped, stitch `1..N` capping, stitch `N+1` restoration, stitch-10 `0xFFE9BDAC` non-re-arm, mid-window `0x11DBD & 0x10` lookahead clamping (`Stitches 2..N`), post-long-jump (`-0x80 0x01`) arming, slow long-stitch passthrough (`idx[1..2] <= 8` unchanged), cross-feature Plan A Re-Home -> Plan B arming, and zero stock instruction modifications with `--tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock`.
- **Candidate 7 (`TestCornerPause`)**: Verified all 5 pre-entry safety gates (`DAT_00012b68`, `0x13010`, `0x101F0`, `0x11DBC`, `PORTD.6`), full 6-waypoint CW tour (`TL -> TR -> BR -> BL -> Design Center (0xFFEB302A) -> Return`), mid-sequence Needle-Down guard, `emb_ui_ffeb2b1e(0)==0` stay-paused safety with `DAT_000020b9` popup cleanup, and `SET` mid-sequence abort with `DAT_00013008 & 0xF8 == 0` and balanced `SP` / `R6–R13`.
- **Candidate 5 (`TestDiagnosticOverlay`)**: Verified cold-boot SRAM garbage rejection (`NO CRIT FAULT` / `NO POPUP LATCHED`), Page 1 throttled live auto-refresh, dual-slot critical protection (`0x19`/`0x07`/`0x0F` at `0x0001E810` preserved when `0x1B`/`0x21` popups overwrite `0x0001E828`), and unattached Sewing Mode 4 (`Set -> i`) hex rendering & clean LCD exit preserving `mode=4`.
- **Candidate 8 (`TestPedalAndReverse`)**: Verified 64-byte soft LUT monotonicity (`idx[0]=2, idx[16]=8, idx[32]=17, idx[48]=29, idx[63]=40`, safe Tier-2 floor) in `sew_periodic_housekeeping`, `stock` 7-scan default (`~13.1 ms`), isolated `fast_reverse` (`K41 = 3` scans `~5.6 ms` while `K28/K32/K19 = 7` scans, 2-scan bounce rejected), and `global3` strictly 1-byte `0xFFE8864D: 7 -> 3`.

---

## 5. Additional Modules (Candidates 7, 5, and 8)

- **Candidate 7 (Discrete Corner-Pause, `K23` `Mem ->` @ `0xFFE4B1A8`)**: Steps clockwise through the 4 design corners (`0xFFEB3412/35CA/36A6/34EE`) and **Design Center** (`0xFFEB302A` with `DAT_0001300b |= 1`) before calling `emb_ui_ffeb2b1e(0)` to return. Every step checks Needle TDC UP (`PORTD.6`), clears `DAT_000020b9 = 0` on modal redraw, and checks `emb_ui_ffeb2b1e(0)` `R1 != 0`.
- **Candidate 5 (Diagnostic LCD Overlay, `K17` `i` @ `0xFFE4B190` Emb / `0xFFE0323C` Sew)**: Opens in either Embroidery Settings or Sewing Settings (`mode=4`). **Page 1** auto-refreshes live GPIO ports, ADC rings, TPU PWM, encoder edges/gap, and homing flags when `sew_hw_ffe6a086() == 0` sees a delta; **Page 2** (`0x0001E810`) latches Last Critical Fault (`0x19`, `0x07`, `0x0F`) and exact `[SP]` caller PC; **Page 3** (`0x0001E828`) latches Last Popup, both protected by magic `0x44494147`.
- **Candidate 8 (Foot-Pedal LUT & Reverse Debounce)**: `--pedal-lut soft` (`p=1.45` at `0xFFE38E3C..7B`) uses a Tier-2 floor because Tier 1 at `0xFFE02580[1]` averages `2.79 < 3` encoder edges/window (`sew_hw_ffe7343d` stall threshold). `--reverse-debounce` defaults to `stock` (`7` scans at `~1.867 ms`/CMT0 scan), with opt-in `fast_reverse` (`0xFFE6A12B`, `K41` only -> `3` scans) or `global3` (`0xFFE8864D: 7 -> 3`).

---

## 6. The emulator (pre-flash check)

`emulator/SewingEmulator.java` runs the firmware on Ghidra's P-Code emulation framework (RX processor module). It
is **not** a cycle-accurate model; it provides just enough hardware to boot:

- LCD frame buffer capture (128×64, 1 bpp) and a web front panel with a key matrix,
- timer tick / ADC values (foot pedal, speed slider),
- a virtual data-flash EEPROM (so saving settings does not trigger the firmware's hardware-error halt),
- embroidery-unit stubs: sensors report "attached", homing and carriage moves complete quickly by default,
- native shortcuts for slow image-processing helpers so design previews appear in seconds.

Check mode (`--check`) boots for a fixed number of steps and reports: checksums, bootloader untouched, reset vector
sane, reached `main`, main loop running, no CPU exception / fatal-halt, stack within bounds. Passing does **not**
prove the machine mechanics are fine.

---

## 7. Doing your own reverse engineering

This repo deliberately ships no analysis database. To explore your own firmware:

1. `python3 tools/lof_tool.py unpack firmware/OP314057A.lof work/stock.bin`
2. Import `work/stock.bin` in Ghidra, language *Renesas RX* (little endian, RXv1/v2), base address `0xFFE00000`.
3. Map RAM at `0x00000000` (128 KiB), peripherals at `0x00080000` and data flash at `0x00100000`.
4. Locate things from the outside in: the reset vector at `0xFFFDBFFC`, then `main`, then strings shown on the
   LCD, then the timer interrupt handlers (the stepper ramps are read there).

Keep your Ghidra project and decompiler output **local** (they are git-ignored).

---

## Limitations

- Tested on a real variant-A machine (`OP314057A`); still, whenever flashing a new custom build or custom speed table, start on scrap fabric at low speed and watch the first moves.
- Only firmware `OP314057A` v00057 (hardware variant A) is supported; the patch addresses are specific to it.
- Slower Table A profiles increase jump duration on large designs (`+37.63 ms` at 2965 Hz or `+56.67 ms` at 2600 Hz per 10 mm jump under the real asymmetrical ISR trace).
- **Park Position caveat**: Stock Park Position (`emb_ui_ffead04f`) only checks active stitching, not `DAT_00012b68` homing faults. Complete Re-Home before invoking Park Position if an earlier homing attempt aborted.
- Re-Home & Resume assumes the fabric stays hooped and the hoop clips back into the same position.
