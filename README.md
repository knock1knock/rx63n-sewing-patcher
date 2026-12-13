# rx63n-sewing-patcher

Open-source custom firmware patcher and emulator for Renesas RX63N-based sewing and embroidery machines (firmware **`OP314057A`**, v00057). Patch **your own copy** of the stock firmware file, preview it in the built-in emulator, and flash it via USB.

## Custom Menus (Emulator LCD Screenshots)

| Re-Home & Resume (`Set` → `alt.`) | Auto-Rewind (`−` / `+`) | `0.1 mm` Micro-Nudge (`Arrows`) |
| :---: | :---: | :---: |
| ![Re-Home Confirm](docs/images/02_rehome_confirm.png) | ![Re-Home Complete & Rewind](docs/images/03_rehome_complete.png) | ![Micro-Nudge 0.1 mm](docs/images/04_rehome_nudge.png) |
| **Corner-Pause `1/5` (`Set` → `♥→`)** | **Corner-Pause `5/5` (`CENTER`)** | **Non-Resetting Error Lockout** |
| ![Corner-Pause Top-Left](docs/images/06_corner_pause_tl.png) | ![Corner-Pause Center](docs/images/07_corner_pause_center.png) | ![Frame Sensor Error](docs/images/05_rehome_frame_error.png) |
| **Diagnostic `1/3` Live Sensors (`Set` → `i`)** | **Diagnostic `2/3` Critical Fault** | **Diagnostic `3/3` Last Popup** |
| ![Diagnostic Page 1 Live](docs/images/08_diag_page1_live.png) | ![Diagnostic Page 2 Critical Fault](docs/images/09_diag_page2_crit.png) | ![Diagnostic Page 3 Last Popup](docs/images/10_diag_page3_popup.png) |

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

> [!IMPORTANT]
> **This repository contains NO manufacturer firmware, no dumps, and no decompiled code.**
> You must supply your own `OP314057A.lof` (download it from the manufacturer's official page: <https://manual.pfaff.com/creative-one-five>); the tools patch it locally. Never commit firmware files (`.gitignore` blocks them).

> [!CAUTION]
> **Park Position notice during a homing error:** If a Re-Home attempt aborts with `Start/Move locked.`, complete **Re-Home (`Set` → `alt.`)** before using stock **Park Position**.

## Compatibility / Disclaimer

- **Tested on a real PFAFF creative 1.5** (hardware variant **A**, old cutting mechanism, firmware `OP314057A`) as well as in the full RX63N emulator test suite.
  The official firmware can be downloaded from the manufacturer's page: <https://manual.pfaff.com/creative-one-five>
  This is an unofficial project, not affiliated with or endorsed by the manufacturer; product and brand names belong to their owners and are mentioned only to state compatibility.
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
  --tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock \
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
- Custom `--f-start` / `--f-max` / `--ramp-power` values outside `default`/`conservative` require an explicit PID-calibrated `--motor-tiers` list.

</details>

### Flashing via USB

1. Test flashing once with your **unmodified stock `OP314057A.lof`** first.
2. Copy your chosen patched `.lof` onto a FAT32 USB stick and rename it to **`OP314057A.lof`** in the root folder.
3. Machine **OFF** → insert USB stick → hold **Needle Up/Down + Reverse (`↩`)** → power **ON** and wait for the update to finish.

The tools refuse to write anything in the protected bootloader region (`>= 0xFFFDC000`).

## Pre-Flash Emulator (Optional)

`emulator/` contains a P-Code based RX63N emulator (using Ghidra's emulation framework) with an interactive web front panel so you can boot and test your `.lof` before flashing:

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
| `tools/build_smooth_jump_rehome_mod.py` | Firmware patcher (presets, PID validator, and RXv1 assembler) |
| `tools/lof_tool.py` | Unpack, repack, and verify `.lof` (Motorola S-record) files |
| `emulator/` | Pre-flash emulator + web UI |
| `firmware/` | Put **your** stock firmware here (ignored by git) |

## Issues & Feature Requests

If you run into any bugs, hardware quirks, or have an idea for a new firmware feature, please open a **GitHub Issue** in this repository with your firmware preset/flags and (if applicable) the readout from Diagnostic Page 2/3 (`Set` → `i`).

## License

Public domain ([Unlicense](https://unlicense.org), see `LICENSE`): use it for anything, without restrictions and without any warranty or liability. This does not cover any manufacturer firmware, which is not part of this repo.
