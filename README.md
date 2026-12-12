# rx63n-sewing-patcher

Community tooling for a sewing/embroidery machine based on the Renesas RX63N. It lets you apply six verified
modular features to **your own copy** of firmware `OP314057A` (v00057, 2021-11-15) and test the result in an emulator
before flashing.

## Custom Menus (Emulator LCD Screenshots)

| Re-Home & Resume (`Set` → `alt.`) | Auto-Rewind (`−` / `+`) | `0.1 mm` Micro-Nudge (`Arrows`) |
| :---: | :---: | :---: |
| ![Re-Home Confirm](docs/images/02_rehome_confirm.png) | ![Re-Home Complete & Rewind](docs/images/03_rehome_complete.png) | ![Micro-Nudge 0.1 mm](docs/images/04_rehome_nudge.png) |
| **Corner-Pause `1/5` (`Set` → `♥→`)** | **Corner-Pause `5/5` (`CENTER`)** | **Non-Resetting Error Lockout** |
| ![Corner-Pause Top-Left](docs/images/06_corner_pause_tl.png) | ![Corner-Pause Center](docs/images/07_corner_pause_center.png) | ![Frame Sensor Error](docs/images/05_rehome_frame_error.png) |
| **Diagnostic `1/3` Live Sensors (`Set` → `i`)** | **Diagnostic `2/3` Critical Fault** | **Diagnostic `3/3` Last Popup** |
| ![Diagnostic Page 1 Live](docs/images/08_diag_page1_live.png) | ![Diagnostic Page 2 Critical Fault](docs/images/09_diag_page2_crit.png) | ![Diagnostic Page 3 Last Popup](docs/images/10_diag_page3_popup.png) |

See [docs/USER_MANUAL.md](docs/USER_MANUAL.md) for the full step-by-step operator guide.

1. **Option A Shaped Smooth-Jump** – power-law shaped X/Y jump ramps (`f_k = sqrt(f_start^2 + (f_max^2 - f_start^2) * (k / 13)^p)`, default `p = 1.25` via `--ramp-power`, keeping stock stepper ISRs untouched and both `T0->T1` launch and asymmetric `T2->T0` braking strictly below stock) paired with nonlinear-PID calibrated continuous-stitch motor speed tiers in `0xFFE49A2F..3A` (preserving short-stitch Table B `idx[6..11]`, runtime literals `{8, 11, 20}`, and audited `idx[0]` floor `< idx[1]`):
   - `--preset default` (`820 -> 2965 Hz`, `p=1.25` -> `OP314057A_SmoothJump_ReHome_2965.lof`, 144.63 ms real-ISR per 10 mm jump, `df_0 = +180.7 Hz`, `T2->T0 = 391.2k/s²`)
   - `--preset conservative` (`820 -> 2600 Hz`, `p=1.25` -> `OP314057A_SmoothJump_ReHome_2600.lof`, 163.68 ms real-ISR per 10 mm jump, `df_0 = +138.6 Hz`, `T2->T0 = 293.3k/s²`)
2. **Plan A — Hardened Re-Home, Auto-Rewind & 0.1 mm Micro-Nudge** – dynamically assembled in blank `0xFF` flash at `0xFFF90000+` (`5,068` bytes total `0xFFF90000..0xFFF913CB` with all default features active; `4,747` bytes `0xFFF90000..0xFFF9128A` with zero-stock-instruction `--tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock`; `PUSHM/POPM R6-R13`, 35 key-table hooks):
   - While paused in Embroidery Mode, press `Set` -> `alt.`, remove the hoop (fabric stays hooped!), press `OK` (locks out motion flags during homing via `apply_lockout()`) to re-home optically without clearing the loaded design, offsets, or stitch index, re-attach the hoop, adjust `--rewind-stitches` (`0..10`, default `8`) with `Stitch -/+` (`K13`/`K14`), raise the needle to TDC (`PORTD.6 == 1`), and press `OK`.
   - Checks `emb_ui_ffeb2b1e(0)` return status (`R1`): keeps `DAT_00012b5c` bit 2 & `DAT_00013010` bit 1 locked out and clears non-blocking popup flag `DAT_000020b9 = 0` before redrawing `RE-HOME COMPLETE!` if returning to paused stitch fails; only restores `DAT_00012b5c |= 4` on confirmed move.
   - Automatically rewinds up to `N` stitches via `emb_vp3_ffe9c823(0)` within the active color block (stops cleanly on `0x11DA0 == 0`, `0x11DC2 <= 1`, or USB/FatFs error `DAT_000101f1 & 0x20`, works for both built-in ROM and USB `.vp3` designs).
   - Guards against no-design-loaded state (`DAT_000101f0 & 1 == 0`): skips auto-rewind and micro-nudge cleanly without unlocking `DAT_00012b5c`.
   - Enters the **0.1 mm Micro-Nudge** screen (`X L/R  Y U/D` directional readout, e.g. `X R0.3  Y U0.2`), gated at every step on **Needle TDC Up** (`PORTD.6`), `±5.0 mm` soft clamp, physical hoop bounds (`-2 - max_raw .. 2 - min_raw`), and live stock design-in-hoop validation (`emb_ui_ffeab925`), with bounded fail-safe `sync_emb_move` (`0x02000000` wait limit for 5.0 mm undo moves + `emb_ui_ffeb1029` coil de-energize & lockout abort on stall), `OK=Resume` (re-arming Plan B tie-in), and `SET=Undo` (reverts nudge offsets while keeping stitch rewind).
   - All 3 homing failures use non-resetting error prompts (`OK=Retry` / `SET=Abort` on frame-sensor failure), keep the loaded design intact, lock out Start/Stop, Foot Pedal, and unhomed stitch/color/mirror/D-pad/baste/trace/center/origin/cut moves while keeping `Set` -> `alt.` safely reachable to recover.
3. **Plan B — Cold-Boot Safe Automatic Tie-In Speed Cap** – enabled by default (`--tiein-stitches 8`, `--tiein-tier 8`; pass `--tiein-stitches 0` to disable):
   - Uses a 32-bit magic-tagged SRAM state word at `0x0001E800..03` (`0x54494501` = armed, `0x54494502` = active) because `_INITSCT` ends at `0x0001D33C`; any arbitrary power-on SRAM garbage clears cleanly to `0` and passes through unclamped.
   - Caps the first `N` (`5..10`) stitches after design start, color change, `-0x80 0x01` long jump completion, Re-Home recovery, or **Start/Stop resume** (including after stitch-7/10 Auto-Stop for Cut, which intentionally re-arms the N-stitch tie-in cap) to `min(requested_tier, CAP_TIER)` without ever overriding a slower manual speed-slider setting or raising slow long-stitch tiers.
4. **Candidate 7 — Discrete Corner-Pause Positioning (`Set` -> `Mem ->` / `K23`)** – enabled by default (`--corner-pause` / `--no-corner-pause`):
   - Steps cleanly clockwise through `TL -> TR -> BR -> BL -> Design Center (0xFFEB302A, DAT_0001300b |= 1) -> Return` with `OK` to advance and `SET` to abort back to the paused stitch.
   - Enforces all 5 safety gates (`DAT_00012b68 & 7 == 0`, `0x13010 & 2`, `0x101F0 & 1`, `0x11DBC & 0x40 == 0`, `PORTD.6 == 1`) before touching `DAT_0001300b`, gates every waypoint transition and `SET` abort on `PORTD.6 == 1`, checks `emb_ui_ffeb2b1e(0)` return `R1 != 0` on return/abort (staying paused + clearing `DAT_000020b9` on `R1 == 0`), and clears `DAT_00013008 & 0xF8`.
5. **Candidate 5 — 3-Page Diagnostic LCD Overlay (`Set` -> `i` / `K17` in Sewing & Embroidery)** – enabled by default (`--diag-overlay`, `--diag-fault-hook`):
   - Works in both **Embroidery Settings** (`0xFFE4B190`) and **Sewing Settings** (`mode=4` @ `0xFFE0323C`, no embroidery unit required; Sewing `SET` exit replays the 5 read-only LCD redraw calls without leaving `mode=4`).
   - **Page 1**: Live auto-refreshing GPIO (`PORTC/7/3/D/8`), ADC rings, TPU PWM, encoder edges/gap, and homing/hoop flags; **Page 2**: Last Critical Fault (`0x19`/`0x07`/`0x0F` @ `0x0001E810`, protected from benign popup overwrites); **Page 3**: Last Popup (`0x0001E828`), both tagged with 32-bit magic `0x44494147` (`"DIAG"`) via the 4-byte `0xFFE8BCC6` hook (`[SP]` caller PC + registers).
6. **Candidate 8 — Soft Foot-Pedal/Slider LUT & Reverse Debounce Modes**:
   - `--pedal-lut soft` (default, `p = 1.45` at `0xFFE38E3C..7B`): verified safe **Tier-2 floor** (`idx[0]=2, idx[16]=8, idx[32]=17, idx[48]=29, idx[63]=40`) avoiding Tier-1 false `0x19` low-speed stalls under load.
   - `--reverse-debounce`: `stock` default (`7` scans / `~13.1 ms`, 0 stock bytes altered); opt-in `fast_reverse` (`6`-byte isolated `K41` hook at `0xFFE6A12B` -> `3` scans / `~5.6 ms`) or opt-in `global3` (`0xFFE8864D: 7 -> 3` globally, with tactile switch-bounce caveat).

> [!IMPORTANT]
> **This repository contains NO manufacturer firmware, no dumps and no decompiled code.**
> You must supply your own `OP314057A.lof` (download it from the manufacturer's official page: <https://manual.pfaff.com/creative-one-five>); the tools patch it
> locally. Never commit firmware files (`.gitignore` blocks them).

> [!CAUTION]
> **Park Position caveat during active homing lockout**: Stock Park Position (`Embroidery Settings` -> `Park`) only checks whether stitching is active, not whether homing is locked out. If a Re-Home attempt aborts with `Start/Move locked.`, complete `Set` -> `alt.` Re-Home before triggering Park Position.

## Compatibility / Disclaimer

- **Tested on a real PFAFF creative 1.5** (hardware variant **A**, old cutting mechanism, firmware `OP314057A`) as well as in the full RX63N emulator test suite.
  The official firmware can be downloaded from the manufacturer's page: <https://manual.pfaff.com/creative-one-five>
  This is an unofficial project, not affiliated with or endorsed by the manufacturer; product and brand names belong
  to their owners and are mentioned only to state compatibility.
- **Flashing modified firmware can brick your machine and voids your warranty. Use at your own risk, no warranty, no liability.**
- Check the laws that apply to you (reverse engineering / interoperability) before using or redistributing anything.

## Usage

Requirements: Python 3.9+. Optional for the emulator: Ghidra 12.x + RX processor module + JDK 21+.

```bash
# 1. put YOUR stock firmware here (git-ignored):
cp ~/Downloads/OP314057A.lof firmware/OP314057A.lof

# 2. build the patched image (checks stock SHA-256 & prints real-ISR --compare table)
python3 tools/build_smooth_jump_rehome_mod.py --preset default --compare
# -> build/OP314057A_SmoothJump_ReHome_2965.lof

# Or build the conservative 2600 Hz preset, or zero-stock-instruction NoCodeHooks fallback:
python3 tools/build_smooth_jump_rehome_mod.py --preset conservative
python3 tools/build_smooth_jump_rehome_mod.py --preset default \
  --tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock \
  --out-lof build/OP314057A_SmoothJump_ReHome_2965_NoCodeHooks.lof \
  --out-bin build/OP314057A_SmoothJump_ReHome_2965_NoCodeHooks.bin
python3 tools/build_smooth_jump_rehome_mod.py --preset conservative \
  --tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock \
  --out-lof build/OP314057A_SmoothJump_ReHome_2600_NoCodeHooks.lof \
  --out-bin build/OP314057A_SmoothJump_ReHome_2600_NoCodeHooks.bin

# Optional flags: --no-corner-pause, --no-diag-overlay, --pedal-lut {stock,soft}, --reverse-debounce {stock,fast_reverse,global3}
python3 tools/build_smooth_jump_rehome_mod.py --preset default --rewind-stitches 8 --tiein-stitches 8 --tiein-tier 8

# 3. optional sanity check
python3 tools/lof_tool.py verify build/OP314057A_SmoothJump_ReHome_2965.lof
```

Custom frequencies (`--f-start` / `--f-max`) or ramp exponents (`--ramp-power != 1.25`) outside the two calibrated presets require an explicit PID-calibrated `--motor-tiers` list preserving `{8, 11, 20}`, and both `T0->T1` launch and `T2->T0` braking steps must remain strictly below stock limits (use `--allow-unsafe-tiers` only to override the dynamics/PID safety checks). Plan B requires `--tiein-stitches` to be `0` (disabled) or `5..10`, and `--tiein-tier` to exist in the active `motor_tiers` list.

Expected stock SHA-256: `d7a9cafe1f46be31ec244b60c50591b47341682f95631376bfed1425cde24621`

### Flashing
1. Test the USB workflow with your unmodified stock `.lof` first.
2. Copy your chosen `.lof` renamed to `OP314057A.lof` at the root of a FAT32 USB stick, nothing else on it.
3. Machine off, stick in, hold **Needle Up/Down + Reverse**, power on, wait for the update to finish.

The tools refuse to write anything at `>= 0xFFFDC000` (USB bootloader / option memory).

## Pre-flash emulator (optional)

`emulator/` contains a P-Code based RX63N emulator (uses Ghidra's emulation framework) with a virtual front panel,
virtual EEPROM and embroidery-unit stubs, so you can boot your patched `.lof` before flashing:

```bash
emulator/sew_emu.sh --check build/OP314057A_SmoothJump_ReHome_2965.lof        # sewing mode
emulator/sew_emu.sh --check --emb build/OP314057A_SmoothJump_ReHome_2965.lof  # embroidery mode
emulator/sew_emu.sh --emb build/OP314057A_SmoothJump_ReHome_2965.lof          # web UI on http://127.0.0.1:8765/
```

## Layout

See [docs/USER_MANUAL.md](docs/USER_MANUAL.md) for the illustrated operator manual with emulator screenshots, and [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) for a technical explanation of the `.lof` format, patches, and emulator.

| Path | Content |
|---|---|
| `tools/lof_tool.py` | unpack / repack / verify `.lof` (Motorola S-record) images |
| `tools/build_smooth_jump_rehome_mod.py` | the patcher (with CLI presets, PID tier validator & minimal RXv1 assembler) |
| `emulator/` | pre-flash emulator + web UI |
| `firmware/` | **your** stock firmware goes here (ignored by git) |

## Issues & Feature Requests

If you run into any bugs, hardware quirks, or have an idea for a new firmware feature, please open a **GitHub Issue** in this repository with your firmware preset/flags and (if applicable) the readout from Diagnostic Page 2/3 (`Set` → `i`).

## License
Public domain ([Unlicense](https://unlicense.org), see `LICENSE`): use it for anything, without restrictions and
without any warranty or liability. This does not cover any firmware, which is not part of this repo.
