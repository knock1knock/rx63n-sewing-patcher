# Custom Firmware Operator Manual (`OP314057A`)

This manual explains how to operate all custom features added to firmware **`OP314057A`** (RX63N sewing/embroidery platform, Hardware Variant **A**, built by [`tools/build_smooth_jump_rehome_mod.py`](../tools/build_smooth_jump_rehome_mod.py)) and shows live screenshots captured from the emulator.

> [!IMPORTANT]
> **Safety first:** Keep fingers clear of the needle bar and carriage rails during every automated movement. Re-Home & Resume, Auto-Rewind, Micro-Nudge, and Corner-Pause check **Needle TDC Up** before moving, and lock out embroidery motion until homing succeeds. Never use **Park Position** while `Start/Move locked.` is active — complete **Re-Home (`Set` -> `alt.`)** first.

---

## Quick-Reference Button Map

| Front-Panel Button | Keycode | Custom Function in Patched Firmware |
|---|---|---|
| **`Set`** | `K19` (`0x13`) | Opens **Embroidery Settings** (`scr=0x01`) even during homing lockout; cancels/exits or **Undoes** Micro-Nudge offsets (`SET=Undo`); aborts Corner-Pause (`SET=Exit`) or exits Diagnostic Overlay (`SET=Exit`). |
| **`alt.`** | `K18` (`0x12`) | **In `Set` (Embroidery):** launches **Re-Home & Resume**. |
| **`♥→` (Memory)** | `K23` (`0x17`) | **In `Set` (Embroidery):** launches **Discrete Corner-Pause** (`TL -> TR -> BR -> BL -> Center -> Return`). |
| **`i` (Info)** | `K17` (`0x11`) | **In `Set` (Embroidery OR Sewing, no embroidery unit needed):** launches the **3-Page Diagnostic LCD Overlay**. |
| **`−` / `+` (Width)** | `K13` / `K14` | **On `RE-HOME COMPLETE!`:** adjusts **Auto-Rewind** count (`0..10` stitches, default `08`). |
| **Arrows `◀ ▲ ▼ ▶`** | `K28`–`K31` | **In Micro-Nudge:** jogs design placement in `0.1 mm` steps (`X L/R`, `Y U/D`, up to `±5.0 mm` / hoop bounds). **In Diagnostic:** steps pages. |
| **`OK`** | `K32` (`0x20`) | Confirms prompts, advances Corner-Pause waypoints, steps Diagnostic pages, and commits Micro-Nudge alignment. |
| **`▶■` (Start/Stop)** | `K42` (`0x2A`) | Resumes embroidery once unlocked and **automatically re-arms** the `N`-stitch Tie-In speed cap. |
| **`↩` (Reverse)** | `K41` (`0x29`) | Stock `7`-scan debounce (`~13.1 ms`) by default; optional `--reverse-debounce fast_reverse` (`~5.6 ms` isolated to Reverse). |

![Embroidery Settings Menu (Set -> scr=0x01)](images/01_emb_settings.png)
*Embroidery Settings (`Set`): press **`alt.`** for Re-Home & Resume, **`♥→`** for Corner-Pause, or **`i`** for the Diagnostic Overlay.*

---

## 1. Option A Shaped Smooth-Jump (Automatic — Always Active)

Long embroidery jumps (`> 4.5 mm`) and continuous long stitches use a power-law shaped X/Y acceleration curve (`p = 1.25`) instead of stock firmware's abrupt `950 -> 4077 Hz` ramp. Both initial launch (`T0 -> T1`) and the stock ISR's asymmetric braking step (`T2 -> T0`) stay strictly softer than stock while main-motor speed tiers (`0xFFE49A2F..3A`) are calibrated to preserve needle-up clearance.

| Profile (`--preset`) | Step Rate | Real-ISR `10 mm` Jump | `T0->T1` Launch | `T2->T0` Braking | Best For |
|---|---|---|---|---|---|
| Stock `OP314057A` | `950 -> 4077 Hz` | `107.00 ms` | `+240.2 Hz` | `572.0k/s²` | Light cotton + rigid stabilizer only |
| **`default` (`2965`)** | `820 -> 2965 Hz` | `144.63 ms` (`+37.63 ms`) | `+180.7 Hz` | `391.2k/s²` | General everyday embroidery (best speed/torque balance) |
| **`conservative` (`2600`)** | `820 -> 2600 Hz` | `163.68 ms` (`+56.67 ms`) | `+138.6 Hz` | `293.3k/s²` | Heavy canvas, denim, thick towels, or layered fleece |

---

## 2. Automatic Tie-In Speed Cap (`--tiein-stitches 8`)

Automatically caps motor speed during the first **`8` stitches** (configurable `5..10`, capped at `--tiein-tier 8`, or `--tiein-stitches 0` to disable completely) whenever starting or restarting a stitch sequence:

- **Triggers on:** design start, color change, completion of a long jump (`-0x80 0x01`), return from **Re-Home & Resume**, and pressing **`▶■` (Start/Stop)** to resume (including resuming after stitch-7/10 Auto-Stop for Cut).
- **Respected limits:**
  - Never overrides a slower manual front-panel **Speed Slider** setting (`sew_periodic_housekeeping` keeps the lower of the two).
  - Never speeds up slow long stitches (tiers `<= 8`, such as `4`, `5`, or `7`, pass through unchanged).
  - Automatically restores full cruise speed cleanly at stitch `N + 1` (ignores normal stitch-10 lookahead calls).

---

## 3. Re-Home & Resume + Auto-Rewind + `0.1 mm` Micro-Nudge

Use this workflow anytime a thread snag, heavy fabric drag, or bump causes the embroidery carriage to skip stepper steps and lose center registration. **Leave the fabric hooped** so hoop re-attachment keeps registration.

### Step-by-Step Operation

1. **Stop stitching (`▶■`)** and press **`Set` (`K19`)** to open **Embroidery Settings**.
2. Press **`alt.` (`K18`)** to open **`RE-HOME & RESUME`**:
   - **To abort without homing:** press **`Set`** (`SET=Cancel`). Your design and stitch number remain untouched.
   - **To home:** remove the hoop (**keep fabric clamped inside the hoop!**), ensure the needle & presser foot are raised, and press **`OK`**.

![Re-Home & Resume Confirmation Screen](images/02_rehome_confirm.png)

3. **Optical Homing:** Motion controls are temporarily locked out (`apply_lockout()`) while the X/Y carriage re-homes (`HOMING CARRIAGE... Please wait...`). Your design, transforms, placement offsets, and stitch count stay in memory.
   - *If homing fails* (blocked rail, hoop collision, or frame sensor obstruction): a non-resetting error screen appears (such as **`FRAME SENSOR ERROR`** below) instead of rebooting the machine. On `FRAME SENSOR ERROR`, clear the obstruction and press **`OK`** to retry or **`Set`** to abort safely. All motion keys (`Start/Stop`, Pedal, D-pad, Stitch `+/-`, Color `+/-`, Trace, Center, Origin, Baste, Cut) remain locked while **`Set` -> `alt.`** stays reachable so you can fix the obstruction and try again. *(Do not trigger Park Position while locked out.)*

![Non-resetting Frame Sensor Error Screen](images/05_rehome_frame_error.png)

4. **Re-Attach & Select Auto-Rewind (`RE-HOME COMPLETE!`):**
   - Clip the hoop firmly back onto the carriage arm.
   - Use **`−` / `+` (`K13` / `K14`)** to adjust **Auto-Rewind** between **`00`** and **`10`** stitches (default `08`). Rewind stops automatically at the start of the active color block (`0x11DA0 == 0` / `0x11DC2 <= 1`) so it never crosses into a previous color.
   - Ensure the **needle is up at TDC** (`PORTD.6 == 1` — pressing `OK` with the needle down emits an error beep and stays on this screen).
   - Press **`OK`**. The carriage smoothly moves back to the paused coordinate and rewinds `N` stitches (for both built-in designs and USB `.vp3` streams).

![Re-Home Complete and Auto-Rewind Adjuster](images/03_rehome_complete.png)

5. **Optional `0.1 mm` Micro-Nudge (`MICRO-NUDGE (0.1mm)`):**
   - If the needle is still slightly off your target stitch hole after homing, tap **`◀` / `▶` / `▲` / `▼`** to nudge the pattern placement in exact **`0.1 mm` steps**.
   - The screen displays clear directional offsets (`X L/R`, `Y U/D`, e.g. `X R0.3  Y U0.2`, or `0.0` at zero).
   - Safety interlocks block every move (error beep, zero movement) if the needle is not at TDC UP, if accumulated nudge reaches `±5.0 mm`, or if the shifted design would exceed physical hoop bounds.
   - Press **`OK`** to commit the new offset and arm the 8-stitch Tie-In speed cap, or press **`Set`** (`SET=Undo`) to revert *only* the Micro-Nudge offset while keeping your stitch rewind.

![Micro-Nudge 0.1 mm Alignment Screen](images/04_rehome_nudge.png)

6. **Press `▶■` (Start/Stop)** to resume embroidering smoothly.

---

## 4. Discrete Corner-Pause Positioning (`Set` -> `♥→`)

Unlike stock continuous Trace, **Discrete Corner-Pause** moves to one bounding waypoint at a time and waits for you to inspect fabric placement and hoop clearance before pressing **`OK`** to advance.

1. While paused with a loaded, validly homed design (motor idle, needle up at TDC), open **`Set` (`K19`)** and press **`♥→` (`K23`)**.
2. The carriage steps clockwise through all **5 inspection waypoints** in order:
   1. **`1/5: TOP-LEFT`**
   2. **`2/5: TOP-RIGHT`**
   3. **`3/5: BOT-RIGHT`**
   4. **`4/5: BOT-LEFT`**
   5. **`5/5: CENTER`** *(Design Center via `0xFFEB302A` with `DAT_0001300b |= 1`)*
3. At **`5/5: CENTER`**, pressing **`OK`** smoothly returns the carriage to your paused stitch (`Return`). Press **`Set`** at any waypoint to abort and return directly to the paused stitch.
4. **Needle-Down Safety Gate:** Entering Corner-Pause, advancing with **`OK`**, and aborting with **`Set`** all require **Needle TDC Up** (`Needle UP -> step`). If the needle is down, the machine beeps and stays parked on the current waypoint.

- Corner 1/5 Top-Left: ![Corner-Pause 1/5 Top-Left](images/06_corner_pause_tl.png)
- Center 5/5: ![Corner-Pause 5/5 Design Center](images/07_corner_pause_center.png)

---

## 5. 3-Page Diagnostic LCD Overlay (`Set` -> `i`)

Inspect live hardware sensors, motor PWM/encoder telemetry, and the **exact firmware caller PC** behind generic alerts like *"Machine needs to rest"* (`0x19`), *"Check needle thread"* (`0x07`), or *"Remove thread jam"* (`0x0F`). Works in **both Embroidery Settings and plain Sewing Settings** (even with the embroidery unit detached!).

- **To open:** press **`Set` (`K19`)** -> **`i` (`K17`)**.
- **To switch pages:** press **`OK`** or **Up/Down/Left/Right Arrows**.
- **To exit:** press **`Set` (`K19`)** (returns cleanly to the Settings screen without toggling out of Settings mode).

![Sewing Settings Mode 4 (No Embroidery Unit Needed)](images/11_sew_settings.png)
*Sewing Settings (`Set`): press **`i`** here to inspect sewing stall/thread/cutter diagnostics without attaching the embroidery unit.*

- Page 1 Live Sensors: ![Diagnostic Page 1 — Live Sensors](images/08_diag_page1_live.png)
- Page 2 Protected Critical Fault: ![Diagnostic Page 2 — Protected Critical Fault](images/09_diag_page2_crit.png)
- Page 3 Last Popup: ![Diagnostic Page 3 — Last Popup](images/10_diag_page3_popup.png)

### Page 1 (`DIAG 1/3 LIVE`) — Auto-Refreshing Live Telemetry

Page 1 automatically refreshes the LCD whenever any monitored GPIO port, ADC value, PWM duty, encoder reading, or homing flag changes (no keypress needed):

| LCD Field | Source Address | Meaning |
|---|---|---|
| `C:XX` | `PORTC_PIDR` (`0x0008C04C`) | Bit `0` (`0x01`): needle-thread break optical sensor pulse; Bit `1` (`0x02`): presser foot down/up switch (`1` = down). |
| `7:XX` | `PORT7_PIDR` (`0x0008C047`) | Port 7 digital inputs (hoop / unit sensor switches). |
| `3:XX` | `PORT3_PIDR` (`0x0008C043`) | Bit `5` (`0x20`): thread-cutter knife home switch. |
| `D:XX` | `PORTD_PIDR` (`0x0008C04D`) | **Bit `6` (`0x40`): Needle TDC UP opto-sensor** (`1` = needle safely UP, e.g. `FF`/`40`; `0` = needle DOWN, e.g. `BF`). |
| `8:XX` | `PORT8_PIDR` (`0x0008C048`) | Port 8 digital inputs. |
| `A0:XX` / `A1:XX` | `0x00000952` / `0x00000954` | Smoothed 8-bit ADC channels: `A0` = front-panel **Speed Slider**, `A1` = **Foot Pedal**. |
| `P:XXXX` | `TPU0_TGRB` (`0x0008811A`) | Active 16-bit main-motor PWM timer compare value. |
| `E:XX` | `DAT_00000933` (`0x00000933`) | Encoder edges counted in current PID window (`< 3` can trip low-speed stall). |
| `T:XX/XX` | `0x00000940` / `0x00000941` | Target speed tier / actual ramped motor speed tier (`0x00`–`0x28`, decimal `0`–`40`). |
| `H:AA/BB/CC` | `0x12B66` / `0x12B67` / `0x12B68` | Embroidery homing bytes: Active / Done (`07` = all axes done) / Fault (`01`=XY, `02`=bounds, `04`=frame). |

### Page 2 (`DIAG 2/3 CRIT FAULT`) & Page 3 (`DIAG 3/3 LAST POPUP`)

- **Protected Critical Slot (Page 2):** Captures only critical stops (`CD:19`, `CD:07`, `CD:0F`) into magic-tagged SRAM `0x0001E810`. Subsequent routine reminders (`CD:1B` Lower foot, `CD:21` Raise needle) update **Page 3 (`0x0001E828`)** *only*, so your real fault cause is never overwritten before you can inspect it.
- **Cold-boot safety:** Uninitialized SRAM garbage displays **`NO CRIT FAULT`** / **`NO POPUP LATCHED`**.
- **Decoding `PC:XXXXXXXX` for Alert `CD:19` (*"Machine needs to rest"*):**

| Captured `PC:` Range | Trigger Routine | Root Cause Behind Alert `0x19` |
|---|---|---|
| `FFE7271E .. FFE727FF` | `sew_hw_ffe7271e` | Motor driver overheat / hardware trip flag. |
| `FFE7318C .. FFE732FF` | `sew_hw_ffe7318c` | PID saturation (`param == 999`, `0x0969 == 0`). |
| `FFE733DA .. FFE7343C` | `sew_hw_ffe733da` | Encoder timeout (`G >= 0x01F5`, zero encoder pulses — check encoder disc/belt/jam). |
| `FFE7343D .. FFE7355F` | `sew_hw_ffe7343d` | Low-speed stall (`E < 3` edges, as shown in `PC:FFE73452 E:02`) or braking timeout (`0x0946 == 0`). |

*(For `CD:07` check `PC:FFE73CEA`–`FFE73DFE` / `PORTC.0`; for `CD:0F` check cutter home switch `PORT3.5` = `0x20`.)*

---

## 6. Smooth Foot-Pedal LUT & Reverse Debounce Options

- **Smooth Foot-Pedal & Speed-Slider Curve (`--pedal-lut soft`, default):** Reshapes the 64-byte lookup table at `0xFFE38E3C..0xFFE38E7B` (`p = 1.45`) with a verified safe **Tier-2 floor** (`idx[0]=2, idx[16]=8, idx[32]=17, idx[48]=29, idx[63]=40`), giving finer low-speed feathering without risking Tier-1 false `0x19` stall lockouts under heavy fabric.
- **Reverse Button Debounce (`--reverse-debounce`):**
  - **`stock` *(default)*:** `7` CMT0 matrix scans (`~13.1 ms`), zero stock instruction hooks.
  - **`fast_reverse` *(opt-in)*:** `6`-byte isolated hook at `0xFFE6A12B` lowering **only `↩` (`K41`)** to `3` scans (`~5.6 ms`) while leaving all other 47 keys at `7` scans.
  - **`global3` *(opt-in)*:** Changes `0xFFE8864D` (`7 -> 3`) globally across all 48 keys (switch-bounce risk on worn dome switches).

---

## 7. Build Variants & USB Flashing

| Build `.lof` File | Jump Peak | Stock Code Bytes Altered | Use Case |
|---|---|---|---|
| `OP314057A_SmoothJump_ReHome_2965.lof` | `2965 Hz` | `14 B` (`10 B` Tie-In + `4 B` Fault PC) | **Recommended daily build** — all features enabled |
| `OP314057A_SmoothJump_ReHome_2600.lof` | `2600 Hz` | `14 B` (`10 B` Tie-In + `4 B` Fault PC) | Heavy fabrics / maximum stepper torque margin |
| `OP314057A_SmoothJump_ReHome_2965_NoCodeHooks.lof` | `2965 Hz` | **`0 B`** (tables, key pointers & `0xFFF90000+` overlay only) | Zero-stock-code fallback (omits Tie-In & Fault PC capture) |
| `OP314057A_SmoothJump_ReHome_2600_NoCodeHooks.lof` | `2600 Hz` | **`0 B`** | Zero-stock-code conservative build |

### USB Flashing Procedure
1. Test flashing once with your **unmodified stock `OP314057A.lof`** first to verify your USB stick works with the machine's bootloader.
2. Copy your chosen patched `.lof` to a FAT32-formatted USB stick and **rename it to `OP314057A.lof`** in the root directory.
3. Power the machine **OFF**, insert the USB stick, hold **Needle Up/Down + Reverse (`↩`)**, power **ON**, and wait until the update finishes.

> [!NOTE]
> The patcher never modifies any flash byte at `>= 0xFFFDC000`, so the USB recovery bootloader always remains intact.
