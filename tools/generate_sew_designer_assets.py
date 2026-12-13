#!/usr/bin/env python3
"""
Single-source machine specification generator for the USB Sewing Pattern Designer.

Verified against OP314057A ROM constants (when present at build/OP314057A.bin) and emits BOTH:
  1. tools/sew_pattern_designer/machine_limits.json
  2. Inline JSON fallback (<script id="machine-limits-fallback">) inside
     tools/sew_pattern_designer/index.html

so file:// offline usage and http.server usage read identical hardware constants from one source.
"""

import json
import os
import re
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
DESIGNER_DIR = os.path.join(SCRIPT_DIR, "sew_pattern_designer")
LIMITS_JSON_PATH = os.path.join(DESIGNER_DIR, "machine_limits.json")
INDEX_HTML_PATH = os.path.join(DESIGNER_DIR, "index.html")
STOCK_BIN_PATH = os.path.join(ROOT_DIR, "build", "OP314057A.bin")

FLASH_BASE = 0xFFE00000

# Verified ROM constants from OP314057A
CANONICAL_TWIN_TABLE = [54, 50, 45, 40, 30, 10]  # DAT_0001c6c4 (tenths of mm scaled out of 70)
CANONICAL_FEED_LUT = [
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16,
    17, 18, 19, 20, 21, 22, 23, 24, 25, 25, 26, 27, 28, 29, 30, 31, 32,
    33, 33, 34, 35, 36, 37, 38, 38, 39, 40, 41, 42, 43, 44, 45, 46, 46,
]  # DAT_0001c6ca[0..50] (0.1 mm LUT)
CANONICAL_TENSION_LUT = {
    0: 16, 1: 15, 2: 18, 3: 18, 4: 22, 5: 20, 6: 25, 8: 40,
}  # 0xFFE037B8 rows (8 B stride; row 7 is 0 / invalid, >=9 OOB)


def verify_against_stock_rom(rom_path: str) -> None:
    """When OP314057A.bin is present locally, assert every constant matches ROM bytes."""
    if not os.path.exists(rom_path):
        return
    with open(rom_path, "rb") as f:
        rom = f.read()
    twin = list(rom[0xFFE62F60 - FLASH_BASE : 0xFFE62F60 - FLASH_BASE + 6])
    if twin != CANONICAL_TWIN_TABLE:
        raise RuntimeError(f"Twin-needle ROM table mismatch: {twin} != {CANONICAL_TWIN_TABLE}")
    feed = list(rom[0xFFE62F66 - FLASH_BASE : 0xFFE62F66 - FLASH_BASE + 51])
    if feed != CANONICAL_FEED_LUT:
        raise RuntimeError(f"Feed calibration LUT mismatch in ROM: {feed[:10]}...")
    for idx, expected in CANONICAL_TENSION_LUT.items():
        val = rom[0xFFE037B8 - FLASH_BASE + idx * 8 + 1] >> 1
        if val != expected:
            raise RuntimeError(f"Tension LUT[{idx}] mismatch: {val} != {expected}")
    row7 = rom[0xFFE037B8 - FLASH_BASE + 7 * 8 + 1]
    if row7 != 0:
        raise RuntimeError(f"Unexpected tension LUT[7] value: {row7}")


def build_machine_limits() -> dict:
    return {
        "schema_version": 1,
        "format": {
            "magic_ascii": "SEW1",
            "magic_u32": 0x53455731,
            "version": 1,
            "header_bytes": 16,
            "dir_entry_bytes": 24,
            "native_header_bytes": 22,
            "max_patterns": 16,
            "max_stitches_per_pattern": 250,
            "max_bank_bytes": 6032,
            "max_name_chars": 11,
            "sram_ctrl_addr": "0x0001E840",
            "sram_bank_addr": "0x0001E870",
            "staging_buf_addr": "0x00003000",
            "slot_number": 150,
            "internal_id": 182,
        },
        "mechanics": {
            "throat_plate_mm": 7.0,
            "bight_mm_per_step": 0.125,
            "bight_min_steps": -28,
            "bight_max_steps": 28,
            "bight_center_offset_steps": 40,
            "max_db_per_stitch": 56,
            "forbidden_db_opcode": -128,
            "w_min_default": 0,
            "w_base": 28,
            "w_max_limit": 28,
            "w_step": 2,
            "w_mm_per_unit": 0.25,
            "feed_mm_per_unit": 0.1,
            "feed_min_units": -50,
            "feed_max_units": 50,
            "l_min_default": 0,
            "l_base": 50,
            "l_max_limit": 50,
            "l_thresh_fixed": 0,
            "de1_fixed": 0x15,
            "de3_fixed": 1,
            "de4_fixed": 0,
            "de5_fixed": 0,
            "df0_dd9_u16_be": 0x7D0B,
            "df0_fixed": 1000,
            "dd9_fixed": 11,
            "da7_lo_allowed": [0, 4, 6],
            "da9_allowed": [0, 1, 2, 3],
            "anchor_modes": {"0": "Center", "1": "Left", "2": "Right"},
            "feed_calibration_lut": CANONICAL_FEED_LUT,
            "slew_bight_threshold": 46,
            "slew_feed_threshold": 90,
            "slew_bight_clamp_max": 56,
            "slew_feed_clamp_max": 100,
            "dense_stack_warn_mm": 0.5,
            "reverse_drift_warn_mm": 3.0,
        },
        "needle_plates": [
            {"id": "std_7mm",  "label": "Standard 7.0 mm Plate", "type": "standard", "rom_idx": None, "ratio_70": 70, "max_safe_steps": 28, "twin_mm10": 0},
            {"id": "twin_1_6", "label": "Twin Needle 1.6 mm",    "type": "twin",     "rom_idx": 0,    "ratio_70": 54, "max_safe_steps": (54 * 28) // 70, "twin_mm10": 16},
            {"id": "twin_2_0", "label": "Twin Needle 2.0 mm",    "type": "twin",     "rom_idx": 1,    "ratio_70": 50, "max_safe_steps": (50 * 28) // 70, "twin_mm10": 20},
            {"id": "twin_2_5", "label": "Twin Needle 2.5 mm",    "type": "twin",     "rom_idx": 2,    "ratio_70": 45, "max_safe_steps": (45 * 28) // 70, "twin_mm10": 25},
            {"id": "twin_3_0", "label": "Twin Needle 3.0 mm",    "type": "twin",     "rom_idx": 3,    "ratio_70": 40, "max_safe_steps": (40 * 28) // 70, "twin_mm10": 30},
            {"id": "twin_4_0", "label": "Twin Needle 4.0 mm",    "type": "twin",     "rom_idx": 4,    "ratio_70": 30, "max_safe_steps": (30 * 28) // 70, "twin_mm10": 40},
            {"id": "twin_6_0", "label": "Twin Needle 6.0 mm",    "type": "twin",     "rom_idx": 5,    "ratio_70": 10, "max_safe_steps": (10 * 28) // 70, "twin_mm10": 60},
            {"id": "straight", "label": "Straight Stitch Plate", "type": "straight", "rom_idx": None, "ratio_70": 0,  "max_safe_steps": 0,  "twin_mm10": 0},
        ],
        "tension_presets": [
            {"idx": idx, "rom_val": val, "label": f"Preset {idx} (tension={val})"}
            for idx, val in CANONICAL_TENSION_LUT.items()
        ],
    }


def inject_html_fallback(html_path: str, limits_json_text: str) -> bool:
    if not os.path.exists(html_path):
        return False
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()
    pattern = re.compile(
        r"(<!-- MACHINE_LIMITS_START -->).*?(<!-- MACHINE_LIMITS_END -->)",
        re.DOTALL,
    )
    if not pattern.search(html):
        raise RuntimeError(f"Missing MACHINE_LIMITS_START/END markers in {html_path}")
    block = (
        "<!-- MACHINE_LIMITS_START -->\n"
        '  <script id="machine-limits-fallback" type="application/json">\n'
        f"{limits_json_text}\n"
        "  </script>\n"
        "  <!-- MACHINE_LIMITS_END -->"
    )
    updated = pattern.sub(lambda _: block, html, count=1)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(updated)
    return True


def main() -> int:
    verify_against_stock_rom(STOCK_BIN_PATH)
    limits = build_machine_limits()
    os.makedirs(DESIGNER_DIR, exist_ok=True)
    json_text = json.dumps(limits, indent=2) + "\n"
    with open(LIMITS_JSON_PATH, "w", encoding="utf-8") as f:
        f.write(json_text)
    injected = inject_html_fallback(INDEX_HTML_PATH, json_text.rstrip())
    print(f"Wrote {LIMITS_JSON_PATH}")
    if injected:
        print(f"Updated inline fallback in {INDEX_HTML_PATH}")
    else:
        print(f"Note: {INDEX_HTML_PATH} not created yet; re-run after writing index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
