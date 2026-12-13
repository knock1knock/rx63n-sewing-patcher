# rx63n-sewing-patcher

Open-source custom firmware patcher and emulator for Renesas RX63N-based sewing and embroidery machines (firmware **`OP314057A`**, v00057). Patch **your own copy** of the stock firmware file, preview it in the built-in emulator, and flash it via USB.

## Custom Menus & Tools Showcase

| Re-Home & Resume (`Set` → `alt.`) | Auto-Rewind (`−` / `+`) | `0.1 mm` Micro-Nudge (`Arrows`) |
| :---: | :---: | :---: |
| ![Re-Home Confirm](docs/images/02_rehome_confirm.png) | ![Re-Home Complete & Rewind](docs/images/03_rehome_complete.png) | ![Micro-Nudge 0.1 mm](docs/images/04_rehome_nudge.png) |
| **Corner-Pause `1/5` (`Set` → `♥→`)** | **Corner-Pause `5/5` (`CENTER`)** | **Non-Resetting Error Lockout** |
| ![Corner-Pause Top-Left](docs/images/06_corner_pause_tl.png) | ![Corner-Pause Center](docs/images/07_corner_pause_center.png) | ![Frame Sensor Error](docs/images/05_rehome_frame_error.png) |
| **Diagnostic `1/3` Live Sensors (`Set` → `i`)** | **Diagnostic `2/3` Critical Fault** | **Diagnostic `3/3` Last Popup** |
| ![Diagnostic Page 1 Live](docs/images/08_diag_page1_live.png) | ![Diagnostic Page 2 Critical Fault](docs/images/09_diag_page2_crit.png) | ![Diagnostic Page 3 Last Popup](docs/images/10_diag_page3_popup.png) |
| **USB Custom Stitches (`Set` → `♥→` Sew)** | **Sewing Settings (`Set`)** | **Embroidery Settings (`Set`)** |
| ![USB Custom Stitches](docs/images/12_usb_sew_patterns.png) | ![Sewing Settings](docs/images/11_sew_settings.png) | ![Embroidery Settings](docs/images/01_emb_settings.png) |

| USB Stitch Pattern Designer (Offline Browser App) | Pre-Flash RX63N Emulator & Live Web Front Panel |
| :---: | :---: |
| [![USB Sewing Pattern Designer](docs/images/13_stitch_designer.png)](#custom-sewing-pattern-designer) | [![Pre-Flash RX63N Emulator](docs/images/14_emulator_ui.png)](#pre-flash-emulator-optional) |

## What It Adds

1. **Smoother Jump Ramps (`--preset default` / `conservative`)**
   - Stock firmware accelerates long carriage jumps (`> 4.5 mm`) very aggressively, which can make stepper motors skip steps on heavy fabric or thick stabilizer and ruin design alignment.
   - Replaces the jump ramp with a gentler curve and matches main-motor speeds so the needle stays clear:
     - `default` (`2965 Hz`): best everyday balance of speed and torque.
     - `conservative` (`2600 Hz`): extra torque margin for heavy canvas, denim, towels, or layered fleece.
2. **Re-Home & Resume + Auto-Rewind + `0.1 mm` Micro-Nudge (`Set` → `alt.`)**
   - If a thread snag or heavy fabric drag causes the hoop to lose its zero point mid-design, you can re-home the carriage **without losing your loaded design, placement, or stitch number**.
   - Keep the fabric clamped in the hoop, unclip the hoop to home, clip it back on, optionally rewind `0–10` stitches (`−`/`+`, default `8`) within the current color block, and fine-tune alignment in **`0.1 mm` steps** with the arrow keys before resuming.
   - Built-in safety checks prevent carriage moves while the needle is down, block accidental motion if homing fails (without resetting the machine), and let you undo nudges with `Set`.
3. **Automatic Tie-In Speed Cap**
   - Gently caps stitching speed for the first `8` stitches (configurable `5–10`, or disable with `--tiein-stitches 0`) at design start, after color changes, after long jumps, after Re-Home, or when resuming with Start/Stop.
   - Never overrides a slower front-panel speed slider setting.
4. **Discrete Corner-Pause (`Set` → `♥→`)**
   - Steps clockwise through **Top-Left → Top-Right → Bot-Right → Bot-Left → Design Center → Return**, pausing at each point until you press `OK` (or `Set` to return early), with needle-up safety checks on every move.
5. **3-Page Diagnostic Screen (`Set` → `i`)**
   - Works in both **Embroidery Settings** and **Sewing Settings** (no embroidery unit needed).
   - **Page 1** shows auto-refreshing live hardware sensors, foot pedal / speed slider ADC values, motor PWM, encoder pulses, and homing status.
   - **Pages 2 & 3** record the exact firmware call address behind generic warnings like *"Machine needs to rest"* (`0x19`), *"Check needle thread"* (`0x07`), or *"Remove thread jam"* (`0x0F`), keeping critical faults protected from routine reminders like *"Lower presser foot"*.
6. **Smoother Foot-Pedal Curve & Optional Reverse Debounce**
   - Gives finer low-speed control on the foot pedal and speed slider while staying safely above low-speed motor stall thresholds.
   - Reverse button (`↩`) keeps stock debounce by default, with optional faster-response flags (`--reverse-debounce fast_reverse` or `global3`).
7. **USB Custom Sewing Patterns (`Set` → `♥→` in Sewing Mode) + Local Pattern Designer App**
   - Loads a validated `SEWMOD.BIN` bank (`1–16` custom sewing motifs, up to `250` stitches each) directly from a FAT32 USB stick into unused high SRAM — **zero internal ROM or DataFlash writes**.
   - Re-maps built-in pattern **`#150`** cleanly in RAM when a custom bank is loaded (falling back automatically to stock `#150` on cold boot), with live Needle-Up / Motor-Idle safety gates, width-aware Twin-Needle / Straight-Plate limits, and wrap-around slew clamping.
   - Includes a zero-dependency local web editor (`tools/sew_pattern_designer/index.html`) driven directly by extracted hardware constants (`machine_limits.json`) plus a CLI verifier (`tools/verify_sewmod.py`).

> [!IMPORTANT]
> **This repository contains NO manufacturer firmware, no dumps, and no decompiled code.**
> You must supply your own `OP314057A.lof` (download it from the manufacturer's official page: <https://manual.pfaff.com/creative-one-five>); the tools patch it locally. Never commit firmware files (`.gitignore` blocks them).

> [!CAUTION]
> **Park Position notice during a homing error:** If a Re-Home attempt aborts with `Start/Move locked.`, complete **Re-Home (`Set` → `alt.`)** before using stock **Park Position**.

## Compatibility / Disclaimer

- **Tested on a real PFAFF creative 1.5** (hardware variant **A**, old cutting mechanism, firmware `OP314057A`) as well as in the full RX63N emulator test suite.
  The official firmware can be downloaded from the manufacturer's page: <https://manual.pfaff.com/creative-one-five>
  This is an unofficial project, not affiliated with or endorsed by the manufacturer; product and brand names belong to their owners and are mentioned only to state compatibility.
- **Note on `v0.2.0` (USB Custom Sewing Patterns & Pattern Designer):** Verified in the full RX63N emulator suite (virtual FAT32 USB + sewing stepper execution), **not yet tested on real hardware** — test custom stitches on scrap fabric first, or build with `--no-usb-sew-patterns` to use only the `v0.1.0` hardware-tested feature set. See [CHANGELOG.md](CHANGELOG.md).
- **Flashing modified firmware can brick your machine and voids your warranty. Use at your own risk, no warranty, no liability.**
- Check the laws that apply to you (reverse engineering / interoperability) before using or redistributing anything.

## Quick Start

Requirements: Python 3.9+. Optional for the emulator: Ghidra 12.x + RX processor module + JDK 21+.

```bash
# 1. Put YOUR stock firmware here (git-ignored):
cp ~/Downloads/OP314057A.lof firmware/OP314057A.lof

# 2. Build the recommended daily firmware:
python3 tools/build_smooth_jump_rehome_mod.py --preset default --compare
# -> build/OP314057A_SmoothJump_ReHome_2965.lof

# Optional: heavy-fabric preset (2600 Hz) or zero-stock-instruction fallback:
python3 tools/build_smooth_jump_rehome_mod.py --preset conservative
python3 tools/build_smooth_jump_rehome_mod.py --preset default \
  --tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock --no-usb-sew-patterns \
  --out-lof build/OP314057A_SmoothJump_ReHome_2965_NoCodeHooks.lof \
  --out-bin build/OP314057A_SmoothJump_ReHome_2965_NoCodeHooks.bin

# 3. Verify the generated .lof file:
python3 tools/lof_tool.py verify build/OP314057A_SmoothJump_ReHome_2965.lof
```

<details>
<summary>Advanced builder options</summary>

- `--rewind-stitches 0..10` — default auto-rewind count (default `8`)
- `--tiein-stitches 0 | 5..10` / `--tiein-tier N` — tie-in cap duration & speed tier (default `8` stitches @ tier `8`)
- `--no-corner-pause` / `--no-diag-overlay` / `--no-diag-fault-hook` — disable individual modules
- `--pedal-lut {soft,stock}` — foot-pedal / slider curve (default `soft`)
- `--reverse-debounce {stock,fast_reverse,global3}` — reverse key response (`stock` default)
- `--usb-sew-patterns` / `--no-usb-sew-patterns` — USB-to-RAM custom sewing pattern loader (`enabled` by default)
- Custom `--f-start` / `--f-max` / `--ramp-power` values outside `default`/`conservative` require an explicit PID-calibrated `--motor-tiers` list.

</details>

### Flashing via USB

1. Test flashing once with your **unmodified stock `OP314057A.lof`** first.
2. Copy your chosen patched `.lof` onto a FAT32 USB stick and rename it to **`OP314057A.lof`** in the root folder.
3. Machine **OFF** → insert USB stick → hold **Needle Up/Down + Reverse (`↩`)** → power **ON** and wait for the update to finish.

The tools refuse to write anything in the protected bootloader region (`>= 0xFFFDC000`).

## Custom Sewing Pattern Designer

Design your own decorative/utility stitches offline on the machine's real `0.125 mm` × `0.1 mm` stepper grid with live hardware checks (`7.0 mm` throat plate, Twin-Needle `1.6–6.0 mm` & Straight-Plate guards, `±5.0 mm` feed limits, slew speed caps, and `6,032 B` high-SRAM gauge):

![USB Sewing Pattern Designer](docs/images/13_stitch_designer.png)

```bash
# Open tools/sew_pattern_designer/index.html directly in your browser (or serve locally):
python3 -m http.server 8000 --directory tools/sew_pattern_designer

# Export SEWMOD.BIN from the app, verify it locally, and copy to FAT32 USB root (0:/SEWMOD.BIN):
python3 tools/verify_sewmod.py SEWMOD.BIN
```

On the machine (with **Motor Stopped** and **Needle UP**), press **`Set` → `♥→`** in Sewing Mode to mount USB, select a pattern (`−`/`+`), and press **`OK`** to activate it on slot **`#150`**. See [docs/USER_MANUAL.md](docs/USER_MANUAL.md) ([Deutsch](docs/USER_MANUAL.de.md)) for full editor controls.

## Pre-Flash Emulator (Optional)

`emulator/` contains a Ghidra P-Code based RX63N emulator with an interactive web front panel (`http://127.0.0.1:8765/`) so you can boot, test buttons/LCD menus, and run automated pre-flash safety checks on your `.lof` before flashing:

![Interactive RX63N Pre-Flash Emulator](docs/images/14_emulator_ui.png)

```bash
emulator/sew_emu.sh --check build/OP314057A_SmoothJump_ReHome_2965.lof        # sewing mode check
emulator/sew_emu.sh --check --emb build/OP314057A_SmoothJump_ReHome_2965.lof  # embroidery mode check
emulator/sew_emu.sh --emb build/OP314057A_SmoothJump_ReHome_2965.lof          # web UI on http://127.0.0.1:8765/
```

## Documentation & Layout

| File | Description |
|---|---|
| [docs/USER_MANUAL.md](docs/USER_MANUAL.md) / [Deutsch](docs/USER_MANUAL.de.md) | Illustrated Operator Manual (English & German) with emulator screenshots |
| [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) / [Deutsch](docs/HOW_IT_WORKS.de.md) | Technical deep-dive into the `.lof` format, patches, memory map, and emulator (English & German) |
| [CHANGELOG.md](CHANGELOG.md) | Version history (`v0.1.0` hardware-tested, `v0.2.0` emulator-verified) |
| `tools/build_smooth_jump_rehome_mod.py` | Firmware patcher (presets, PID validator, and RXv1 assembler) |
| `tools/lof_tool.py` | Unpack, repack, and verify `.lof` (Motorola S-record) files |
| `tools/sew_pattern_designer/` | Local offline Custom Sewing Pattern Designer UI + `machine_limits.json` |
| `tools/verify_sewmod.py` | CLI decoder & hardware-bounds verifier for `SEWMOD.BIN` |
| `tools/generate_sew_designer_assets.py` | Single-source spec generator for `machine_limits.json` & inline HTML fallback |
| `emulator/` | Pre-flash emulator + web UI |
| `firmware/` | Put **your** stock firmware here (ignored by git) |

## Issues & Feature Requests

If you run into any bugs, hardware quirks, or have an idea for a new firmware feature, please open a **GitHub Issue** in this repository with your firmware preset/flags and (if applicable) the readout from Diagnostic Page 2/3 (`Set` → `i`).

## License

Public domain ([Unlicense](https://unlicense.org), see `LICENSE`): use it for anything, without restrictions and without any warranty or liability. This does not cover any manufacturer firmware, which is not part of this repo.
