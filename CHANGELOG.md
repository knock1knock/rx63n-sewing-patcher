# Changelog

All notable changes to `rx63n-sewing-patcher` are documented in this file.

---

## [0.2.0] - 2026-12-13 *(Emulator-Verified — Not Yet Tested on Real Hardware)*

> [!WARNING]
> **Hardware Testing Status:** All `v0.2.0` USB Custom Sewing Patterns features, Pattern Designer exports, and firmware hooks passed the full RX63N emulator test suite (including virtual FAT32 USB disk mounting and real sewing stepper execution across all 4 build presets), **but have not yet been tested on real physical hardware**.
> Test custom USB stitches carefully on scrap fabric first, or build with `--no-usb-sew-patterns` to keep only the `v0.1.0` feature set that has already been tested on a real variant-A machine.

### Added
- **USB-to-RAM Custom Sewing Pattern Loader (`--usb-sew-patterns` default, `--no-usb-sew-patterns` disables):**
  - Reads validated `0:/SEWMOD.BIN` banks (`1..16` custom stitches, up to `250` stitches each, `<= 6,032 B` total) from a FAT32 USB stick into unused high SRAM (`0x0001E840..0x0001FFFF`, magic `0x53455731`) with **zero internal Flash ROM or DataFlash writes**.
  - Accessible in Sewing Mode via **`Set` → `♥→` (`K23`)** (`0xFFE03254`) without the embroidery unit attached. Maps the selected motif cleanly onto slot **`#150`** (`ID 182`) while automatically falling back to stock `#150` on cold boot.
  - Safety checks & guards: motor-idle + Needle TDC Up (`PORTD.6 == 1`) gating on entry, clean FatFs unmount/remount across USB stick swaps, active-reload recovery back to stock `#1`, width-aware `W_max` Twin-Needle (`2.0–6.0 mm`) & Straight-Stitch Plate limits (`0xFFE764B1` hook), repeat wrap-around slew clamping (`0xFFE7C71C -> 0xFFE7C7C5` hook), Single-Motif Auto-Stop (`da9 bit 0`), and strict CRC32 / header / `0x80` opcode validation.
- **Offline Interactive USB Sewing Pattern Designer (`tools/sew_pattern_designer/`):**
  - Zero-dependency browser app (`index.html`, `app.js`, `sewmod_codec.js`, `style.css`, `machine_limits.json`) quantized to exact `0.125 mm` bight × `0.1 mm` feed stepper microsteps.
  - Real-time throat-plate boundary visualization (`Standard 7.0 mm`, `Twin Needle 1.6–6.0 mm`, `Straight-Stitch Plate`), reverse-walk drift warnings, dense stitch-stacking alerts, tiled fabric strip preview, `Undo`/`Redo`, `Mirror L/R`, `Mirror Fwd/Rev`, `Scale 80% W`, `Auto-Close Repeat`, `SEWMOD.BIN` import/export, and 3 original geometric sample motifs (`DIAMOND_WAV`, `STAR_MOTIF`, `TWIN_RAIL`).
- **Single-Source Hardware Spec Generator & CLI Verifier:**
  - `tools/generate_sew_designer_assets.py` emits both `machine_limits.json` and the inline `index.html` offline fallback from verified ROM constants (`0xFFE62F60`, `0xFFE62F66`, `0xFFE037B8`).
  - `tools/verify_sewmod.py` decodes and validates exported `SEWMOD.BIN` files offline against `machine_limits.json`.
- **Documentation & Visual Showcase Updates:**
  - Added `docs/images/12_usb_sew_patterns.png`, `docs/images/13_stitch_designer.png`, and `docs/images/14_emulator_ui.png`.
  - Expanded English & German User Manuals (`docs/USER_MANUAL.md`, `docs/USER_MANUAL.de.md`) and `docs/HOW_IT_WORKS*.md` with full guides for the **Stitch Pattern Designer** and **Pre-Flash RX63N Emulator**, and updated `README.md` with visual galleries.
  - Removed internal planning codenames from all documentation for clearer reading.

### Changed
- Unified overlay at `0xFFF90000+` is now `8,472 B` (`36` key hooks, `22 B` stock code hooks) in full builds and `4,750 B` (`35` key hooks, `0 B` stock code hooks) in `NoCodeHooks` builds.

---

## [0.1.0] - 2026-12-13 *(Tested on Real Variant-A Hardware)*

### Added
- **Smooth Jump Ramps (`--preset default` 2965 Hz / `conservative` 2600 Hz):** Power-law shaped (`p = 1.25`) Table A acceleration curves keeping launch and asymmetric ISR braking below stock limits while preserving stock stepper ISRs and PID-calibrated speed tiers (`idx[0..11]`).
- **Re-Home & Resume + Auto-Rewind + `0.1 mm` Micro-Nudge (`Set` → `alt.`):** Non-resetting optical re-homing with homing-error lockout protection across all movement keys, `0–10` stitch color-block-clamped auto-rewind, Needle TDC Up gating, physical & design-bounds checks, and `SET` nudge undo.
- **Automatic Tie-In Speed Cap (`--tiein-stitches 8`):** Caps speed at tie-in start, color changes, long jumps, Re-Home exit, and Start/Stop resume using magic-tagged high SRAM (`0x0001E800`).
- **Discrete Corner-Pause (`Set` → `♥→` in Embroidery):** CW `TL -> TR -> BR -> BL -> Design Center -> Return` with Needle TDC Up gating and `SET` early return.
- **3-Page Diagnostic LCD Overlay (`Set` → `i` in Embroidery & Sewing):** Auto-refreshing live hardware sensor/ADC/PWM/encoder telemetry (`Page 1`), protected critical fault caller-PC latch (`Page 2`, `0x19`/`0x07`/`0x0F`), and last popup latch (`Page 3`).
- **Smooth Foot-Pedal LUT & Optional Reverse Debounce:** Safe Tier-2 floor soft pedal curve (`--pedal-lut soft`) and optional `--reverse-debounce fast_reverse` / `global3`.
- **Pre-Flash RX63N Emulator & Web Front Panel (`emulator/`):** Ghidra RX P-Code emulator with headless `--check` / `--check --emb` verification and interactive browser console.
- **Bilingual Documentation:** English & German operator manuals (`docs/USER_MANUAL*.md`) and technical guides (`docs/HOW_IT_WORKS*.md`).
