#!/usr/bin/env python3
"""
Build the 'Option A Shaped Smooth-Jump + Hardened Re-Home/Nudge + Tie-In
+ Corner-Pause + Diagnostic Overlay + Pedal/Reverse + USB Patterns' firmware for RX63N Sewing Machine (OP314057A).

Modifications (zero writes >= 0xFFFDC000; 0 stock code bytes overwritten with
--tiein-stitches 0 --no-diag-fault-hook --reverse-debounce stock --no-usb-sew-patterns):
  1. Option A Shaped Table A (p = 1.25) + Calibrated Nonlinear-PID Motor Tiers:
     - X-axis Jump Table A (0xFFE5FEFE..0xFFE5FF1F): hold (u16), start (u32), ramp[14] (u16)
     - Y-axis Jump Table A (0xFFE5FFDE..0xFFE6001B): hold (u16), start (u32), ramp[14] (u32)
     - Power-law frequency curve (leaves stock X/Y stepper ISRs untouched):
         f_k   = sqrt(f_start^2 + (f_max^2 - f_start^2) * (k / 13)^power)   for k = 0..13
         T_k   = round(12_000_000 / f_k) - 1   (MTU2/MTU4 TGRA compare-match reload)
         hold  = T_0
         start = 2 * (T_0 + 1) - 1
       At p = 1.25, both launch (T0->T1) and asymmetric ISR braking (T2->T0, skipping T1) stay
       strictly below stock acceleration limits while matching a_max (~387k / 290k steps/s^2) to < 1%.
     - Calibrated Embroidery Speed Tiers (0xFFE49A2F..0xFFE49A3A):
         * default (2965 Hz):      [4, 5, 8, 9, 11, 13, 20, 23, 25, 27, 30, 35]
         * conservative (2600 Hz): [3, 4, 7, 8, 10, 11, 20, 23, 25, 27, 30, 35]

  2. Plan A — Hardened 'Re-Home & Resume + Auto-Rewind + 0.1 mm Micro-Nudge' (0xFFF90000+):
     - Hooked via 1 entry (0xFFE4B194, K18 'alt.') + 31 unhomed-lockout key-table gates.
     - Guards return-to-stitch & Auto-Rewind on Needle TDC UP (PORTD.6 == 1) and checks
       emb_ui_ffeb2b1e(0) return value in R1 (keeping Start/Stop & hoop-ready locked on failure).
     - Loops emb_vp3_ffe9c823(0) up to N times while stopping cleanly on 0x11DA0==0, 0x11DC2<=1,
       or USB/FatFs error (DAT_000101f1 & 0x20).
     - Enters Micro-Nudge (L/R & U/D readout, Needle TDC UP, +-5.0 mm soft clamp, physical &
       emb_ui_ffeab925 hoop bounds checks, bounded sync_emb_move fail-safe raised to 0x02000000).

  3. Plan B — Cold-Boot Safe Automatic Tie-In Speed Cap (--tiein-stitches 8 default, 0 disables).
     - Magic-tagged high SRAM at 0x0001E800..03 (0x54494501 / 0x54494502).

  4. Candidate 7 — Discrete Corner-Pause Positioning (--corner-pause default):
     - Hooked on scr=0x01 K23 ('Mem ->' @ 0xFFE4B1A8). Steps TL -> TR -> BR -> BL -> Center -> Return
       (using verified Design Center 0xFFEB302A with DAT_0001300b |= 1), gating every transition & SET
       abort on Needle TDC UP (PORTD.6 == 1) and verifying emb_ui_ffeb2b1e(0) return R1 != 0.

  5. Candidate 5 — Diagnostic LCD Overlay (--diag-overlay + --diag-fault-hook defaults):
     - Hooked on K17 ('i' Info) in BOTH Emb Settings (0xFFE4B190) and Sewing Settings (0xFFE0323C).
     - 3 pages: Live Auto-Refreshing Sensors, Last Critical Fault (0x19/0x07/0x0F @ 0x0001E810),
       and Last Popup (any @ 0x0001E828), magic-tagged 0x44494147 ("DIAG") via 4-byte hook @ 0xFFE8BCC6.

  6. Candidate 8 — Soft Foot-Pedal/Slider LUT (--pedal-lut soft default) + Reverse Debounce:
     - 64-byte soft curve at 0xFFE38E3C..0xFFE38E7B with verified safe Tier-2 floor & Tier-40 ceiling.
     - --reverse-debounce defaults to 'stock' (0 stock bytes changed); optional 'fast_reverse'
       (6-byte isolated K41 hook @ 0xFFE6A12B: 3 scans vs 7) or 'global3' (0xFFE8864D: 7 -> 3).

  7. USB Custom Sewing Patterns (--usb-sew-patterns default, --no-usb-sew-patterns disables):
     - Reads validated SEWMOD.BIN (1..16 patterns, <= 6,032 B) from FAT32 USB into magic-tagged
       high SRAM (0x0001E840..0x0001FFFF) with zero internal ROM or DataFlash writes.
     - Hooked on Sewing Settings (mode 4) K23 (0xFFE03254) + 2 4-byte code hooks (0xFFE764B1 load,
       0xFFE7C71C wrap-aware slew speed cap -> 0xFFE7C7C5 merge). Disabled cleanly in NoCodeHooks.
"""

import argparse
import hashlib
import math
import os
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)
import lof_tool  # noqa: E402

FLASH_BASE = 0xFFE00000
PCLK_DIV4 = 12_000_000.0
NUM_RAMP_STEPS = 14
DEFAULT_RAMP_POWER = 1.25
MICROSTEPS_PER_MM = 40  # emb_ui_ffeb072e (<<1) * DAT_ffe5ffb0 (2) = 4 per 0.1 mm

# Stock reference values in OP314057A
STOCK_SHA256 = "d7a9cafe1f46be31ec244b60c50591b47341682f95631376bfed1425cde24621"
STOCK_HOLD = 12626
STOCK_START = 25252
STOCK_TABLE_A = [
    12626, 10078, 8386, 7180, 6277, 5575, 5015,
    4557,  4175,  3853, 3576, 3337, 3127, 2942,
]
STOCK_MOTOR_TIERS = bytes([5, 8, 11, 13, 15, 18, 20, 23, 25, 27, 30, 35])
REQUIRED_SPEED_LITERALS = (8, 11, 20)  # Hardcoded arguments passed to emb_ui_ffea84fa()

# Linear legacy baseline (for --compare only; not a flash build preset)
PRIOR_LINEAR_F_START = 820.0
PRIOR_LINEAR_F_STEP = 165.0

# Calibrated Constant-Acceleration Presets
PRESETS = {
    "default": {
        "f_start": 820.0,
        "f_max": 2965.0,
        "motor_tiers": [4, 5, 8, 9, 11, 13, 20, 23, 25, 27, 30, 35],
    },
    "conservative": {
        "f_start": 820.0,
        "f_max": 2600.0,
        "motor_tiers": [3, 4, 7, 8, 10, 11, 20, 23, 25, 27, 30, 35],
    },
}

# ROM PID tables (read dynamically from binary, verified against OP314057A)
ADDR_PID_PULSE_TBL = 0xFFE0254F   # int8[40]
ADDR_PID_PERIOD_TBL = 0xFFE02580  # int8[16]
# 4 * CMT1 / CMT0 = 4 * (32 * 6001) / (512 * 25), * 2 edges per full encoder cycle
K_EDGES_PER_WIN = 2.0 * (4.0 * 32 * 6001) / (512 * 25)
TABLE_A_STITCH_BUCKETS = [
    (1, 12.7, "10.2-12.7mm"),
    (2, 10.1, "7.6-10.1mm"),
    (3, 7.5,  "5.9-7.5mm"),
    (4, 5.8,  "4.7-5.8mm"),
    (5, 4.6,  "3.8-4.6mm"),
]

# Stock OP314057A Symbol & Data Addresses
ADDR_OVERLAY_BASE    = 0xFFF90000  # Inside ~309 KiB free flash (0xFFF8EB3C..0xFFFDBFBF)
ADDR_KEYTBL_EMB_SET  = 0xFFE4B150  # Key dispatch table for Embroidery Settings (scr=0x01)
ADDR_KEYTBL_SEW_SET  = 0xFFE031FC  # Key dispatch table for Sewing Settings (g_CurrentOperatingMode=4)
IDX_INFO_KEY         = 16          # K17 ('i' Info), idx 16 (0-based)
IDX_ALT_KEY          = 17          # K18 ('alt.'), idx 17 (0-based)
IDX_MEM_KEY          = 22          # K23 ('Mem ->' / Heart-arrow), idx 22 (0-based)
ADDR_BEEP_ERROR      = 0xFFE6C1AA  # hw_buzzer_beep_trigger()
ADDR_BEEP_CLICK      = 0xFFE6C192  # sew_hw_ffe6c192(1)
ADDR_LCD_CLEAR       = 0xFFE8D271  # lcd_clear_framebuffer(1)
ADDR_LCD_TEXT        = 0xFFE8F0A8  # lcd_draw_ascii_text(str, color, y, x)
ADDR_LCD_FLUSH       = 0xFFE65D21  # lcd_flush_framebuffer(0, 0, 64, 128, [SP]=0x20CB)
ADDR_POLL_KEY        = 0xFFE6A086  # sew_hw_ffe6a086() -> key code in R1 (0=none, 0x20=OK)
ADDR_EMB_HOME_XY     = 0xFFEB0260  # emb_ui_ffeb0260() -> 1=OK, 0=err
ADDR_EMB_HOME_OFFSET = 0xFFEB03E6  # emb_check_hoop_bounds_a() -> 1=OK, 0=err
ADDR_EMB_HOME_FRAME  = 0xFFEB04BB  # emb_ui_ffeb04bb() -> scans PORT8.2, 1=OK, 0=err
ADDR_EMB_HOME_CLEAN  = 0xFFEB1029  # emb_ui_ffeb1029() -> stop timers & de-energize coils
ADDR_EMB_CUR_POS     = 0xFFEB2B1E  # emb_ui_ffeb2b1e(0) -> moves to exact paused stitch pos (R1=1 OK, 0=fail)
ADDR_EMB_CORNER_TL   = 0xFFEB3412  # emb_ui_ffeb3412(0) -> Corner 0 (TL)
ADDR_EMB_CORNER_TR   = 0xFFEB35CA  # emb_ui_ffeb35ca(0) -> Corner 2 (TR)
ADDR_EMB_CORNER_BR   = 0xFFEB36A6  # emb_ui_ffeb36a6(0) -> Corner 3 (BR)
ADDR_EMB_CORNER_BL   = 0xFFEB34EE  # emb_ui_ffeb34ee(0) -> Corner 1 (BL)
ADDR_EMB_CENTER      = 0xFFEB302A  # emb_ui_ffeb302a(0) -> Design Center when DAT_0001300b & 1 != 0
ADDR_EMB_DRAW_MAIN   = 0xFFEA9545  # emb_ui_ffea9545() -> redraws Main Embroidery screen (scr=0x1c)
ADDR_CHECK_MODE_READY = 0xFFE80B56 # sew_ui_ffe80b56() -> returns 1 if ready for mode switch
ADDR_EMB_DRAW_SET    = 0xFFEA8776  # emb_ui_ffea8776() -> draws Embroidery Settings (scr=0x01)
ADDR_SEW_SET_HDR1    = 0xFFE8EF8B  # sys_fs_ffe8ef8b(1, 2, 10, 1) -> Sewing Settings frame
ADDR_SEW_SET_HDR2    = 0xFFE8D81A  # sys_fs_ffe8d81a(0, 0, 11, 128, [SP]=1) -> Sewing Settings divider
ADDR_SEW_SET_LIST    = 0xFFE951D4  # sys_fs_ffe951d4() -> Sewing Settings menu items
ADDR_STOCK_K19_SET   = 0xFFEAC9FC  # stock K19 (Set) handler on scr=0x1c/1d/1e
ADDR_EMB_REWIND_1    = 0xFFE9C823  # emb_vp3_ffe9c823(char beep) -> 1-stitch rewind (ROM & USB)
ADDR_EMB_MOVE        = 0xFFEB0016  # emb_ui_ffeb0016(short dx, short dy, char mode)
ADDR_EMB_BOUNDS_CHK  = 0xFFEAB925  # emb_ui_ffeab925(char axis) -> live design-in-hoop validator
ADDR_EMB_SPEED_RESET = 0xFFE9BB48  # emb_vp3_ffe9bb48() -> reset speed lookahead & arm tie-in
ADDR_EMB_SPEED_SET   = 0xFFEA84FA  # emb_ui_ffea84fa(byte tier) -> set embroidery motor speed tier
ADDR_LCD_FB          = 0x000020CB  # 128x64 monochrome framebuffer
ADDR_PORT3_PIDR      = 0x0008C043  # PORT3 input data register (bit 5 = 0x20: 1=Cutter Home)
ADDR_PORT7_PIDR      = 0x0008C047  # PORT7 input data register (bit 6 = 0x40: Bobbin Winder SW)
ADDR_PORT8_PIDR      = 0x0008C048  # PORT8 input data register (bits 0..2: X/Y Home & Hoop, active-low)
ADDR_PORTC_PIDR      = 0x0008C04C  # PORTC input data register (bit 1=Foot Down, bit 0=Thread Break)
ADDR_PORTD_PIDR      = 0x0008C04D  # PORTD input data register (bit 6=Needle TDC, bit 5=Stop, bit 0=Enc)
ADDR_TPU0_TGRB       = 0x0008811A  # TPU0_TGRB uint16 main-motor PWM duty (period TGRA=0x05D0)
ADDR_SEW_ENC_EDGES   = 0x00000933  # uint8 encoder edges per 4 CMT1 windows
ADDR_SEW_TGT_TIER    = 0x00000940  # uint8 target main-motor speed tier
ADDR_SEW_ACT_TIER    = 0x00000941  # uint8 active PID speed tier
ADDR_SEW_STALL_CNT   = 0x00000946  # uint8 stall countdown (0x1F -> 0 triggers popup 0x19)
ADDR_SEW_SLIDER_SM   = 0x00000952  # uint16 smoothed Ch0 speed-slider value (0..255)
ADDR_SEW_PEDAL_SM    = 0x00000954  # uint16 smoothed Ch1 foot-pedal value (0..255)
ADDR_SEW_ENC_GAP     = 0x0000096C  # int16 encoder-gap timeout (0x7FFF=idle, >=0x1F5 -> 0x19)
ADDR_OP_MODE         = 0x00001F24  # uint8 g_CurrentOperatingMode (1=Sew, 4=Sew Set)
ADDR_BOOT_FLAGS      = 0x00001ED8  # uint8 g_BootModeFlags (bit 6 = 0x40: normal mode)
ADDR_KEY_DEB_CNT     = 0x000008F8  # uint8 initial-press matrix scan debounce counter
ADDR_POPUP_ACTIVE    = 0x000020B9  # DAT_000020b9: bit 0 = non-blocking popup active
ADDR_SCR_ID          = 0x00012A9C  # Active screen ID
ADDR_SAVED_SCR_ID    = 0x00012B38  # Saved return screen ID when entering Set (scr=0x01)
ADDR_HOMING_ST_0     = 0x00012B66  # Homing active bits
ADDR_HOMING_ST_1     = 0x00012B67  # Homing done bits
ADDR_HOMING_ST_2     = 0x00012B68  # Homing error bits
ADDR_MOTOR_GATE      = 0x00012B5C  # Bit 2 (0x04) enables Start/Stop & foot pedal in emb mode
ADDR_EMB_FLAGS_1     = 0x000101F0  # Bit 0 (0x01) = embroidery design loaded
ADDR_EMB_FLAGS_2     = 0x000101F1  # Bit 5 (0x20) = USB / FatFs read or seek error
ADDR_HOOP_FLAGS      = 0x00013010  # Bit 0 = detected, Bit 1 (0x02) = valid hoop ready for moves
ADDR_MOVE_FLAGS_0    = 0x00013008  # Bits 0..2 = Park/Cut/Center mode; bits 3..7 = C0..C3/Center
ADDR_MOVE_FLAGS_1    = 0x00013009  # Bit 1 (0x02) = suppress Current Pos fallback move
ADDR_MOVE_FLAGS_3    = 0x0001300B  # Bit 0 (0x01) = target Design Center in emb_ui_ffeb302a
ADDR_EMB_STITCH_BUSY = 0x00011DBC  # Bit 6 (0x40) = actively stitching
ADDR_BLK_STITCH_IDX  = 0x00011DA0  # uint16 DAT_00011da0 -> current color-block stitch index
ADDR_DISP_STITCH_NUM = 0x00011DC2  # uint16 DAT_00011dc2 -> displayed stitch number
ADDR_SPEED_WIN_CNT   = 0x00011DDD  # uint8  DAT_00011ddd -> 0..9 speed lookahead window counter
ADDR_CARRIAGE_X      = 0x00012ADA  # int16  DAT_00012ada -> physical carriage X (0.1 mm)
ADDR_CARRIAGE_Y      = 0x00012ADC  # int16  DAT_00012adc -> physical carriage Y (0.1 mm)
ADDR_DESIGN_OFF_X    = 0x0001300C  # int16  DAT_0001300c -> design X offset (0.1 mm)
ADDR_DESIGN_OFF_Y    = 0x0001300E  # int16  DAT_0001300e -> design Y offset (0.1 mm)
ADDR_HOOP_X_MIN_RAW  = 0x00012ABB  # int16  DAT_00012abb -> phys X max = 2 - val
ADDR_HOOP_Y_MIN_RAW  = 0x00012ABD  # int16  DAT_00012abd -> phys Y max = 2 - val
ADDR_HOOP_X_MAX_RAW  = 0x00012ABF  # int16  DAT_00012abf -> phys X min = -2 - val
ADDR_HOOP_Y_MAX_RAW  = 0x00012AC1  # int16  DAT_00012ac1 -> phys Y min = -2 - val
ADDR_X_STEP_BUSY     = 0x00012B65  # bit 0 = X stepper busy
ADDR_Y_STEP_BUSY     = 0x00012B80  # bit 0 = Y stepper busy
ADDR_TIEIN_STATE     = 0x0001E800  # 4B magic-tagged high SRAM above USP (_INITSCT ends @ 0x0001D33C)
TIEIN_MAGIC_ARMED    = 0x54494501  # "TIE\x01"
TIEIN_MAGIC_ACTIVE   = 0x54494502  # "TIE\x02"
TIEIN_IDLE           = 0x00000000
ADDR_DIAG_CRIT_BASE  = 0x0001E810  # 24B magic-tagged critical fault snapshot (codes 0x19/0x07/0x0F)
ADDR_DIAG_LAST_BASE  = 0x0001E828  # 24B magic-tagged last popup snapshot (any 0xFFE8BCC6 call)
DIAG_MAGIC           = 0x44494147  # "DIAG"
DIAG_CRIT_CODES      = (0x19, 0x07, 0x0F)
SYNC_WAIT_MAX_ITERS  = 0x02000000  # Bounded hardware spin-wait (~4.2-6.3 s at 96 MHz ICLK)

# Plan B hook & assertion addresses
ADDR_HOOK_BB48       = 0xFFE9BB48
STOCK_BB48_BYTES     = bytes.fromhex("fbe2dd1d0100")  # MOV.L #0x11DDD, R14 (6 B)
ADDR_HOOK_BB48_RET   = 0xFFE9BB4E
ADDR_HOOK_BC25       = 0xFFE9BC25
STOCK_BC25_BYTES     = bytes.fromhex("05d5c800")      # BSR.A 0xFFEA84FA (4 B)
ADDR_STITCH10_CALL   = 0xFFE9BDA9
STOCK_STITCH10_BYTES = bytes.fromhex("399ffd")        # BSR.W 0xFFE9BB48 (3 B)
ADDR_STITCH10_RETPC  = 0xFFE9BDAC

# Candidate 5 fault-PC capture hook & assertion bytes (sys_fs_ffe8bcc6)
ADDR_HOOK_POPUP      = 0xFFE8BCC6
STOCK_POPUP_BYTES    = bytes.fromhex("60c08289")      # SUB #0xc, SP; MOV.B R1, 0xb[SP] (4 B)
ADDR_HOOK_POPUP_RET  = 0xFFE8BCCA

# Candidate 8 pedal LUT & Reverse debounce hook/bytes
ADDR_PEDAL_LUT       = 0xFFE38E3C
STOCK_PEDAL_LUT      = bytes([
    2, 2, 2, 3, 3, 4, 5, 5, 7, 7, 8, 8, 9, 10, 10, 11,
    12, 12, 13, 14, 14, 15, 16, 16, 17, 18, 19, 19, 20, 20, 21, 22,
    22, 23, 23, 24, 24, 25, 26, 26, 27, 27, 28, 29, 29, 30, 30, 31,
    32, 32, 33, 34, 35, 35, 36, 37, 37, 38, 38, 39, 40, 40, 40, 40,
])
PEDAL_LUT_POWER      = 1.45
ADDR_HOOK_KEYSCAN    = 0xFFE6A12B
STOCK_KEYSCAN_BYTES  = bytes.fromhex("fbe2f8080000")  # MOV.L #0x8f8, R14 (6 B)
ADDR_HOOK_KEYSCAN_RET = 0xFFE6A131
ADDR_DEBOUNCE_IMM    = 0xFFE8864D                     # immediate byte #7 in sew_ui_ffe88645
STOCK_DEBOUNCE_SCANS = 7
FAST_REV_SCANS       = 3
GLOBAL_FAST_SCANS    = 3

# Front-panel key codes returned by sew_hw_ffe6a086()
KEY_STITCH_MINUS     = 0x0D  # K13
KEY_STITCH_PLUS      = 0x0E  # K14
KEY_SET              = 0x13  # K19
KEY_LEFT             = 0x1C  # K28 (stock dx=+1)
KEY_DOWN             = 0x1D  # K29 (stock dy=-1)
KEY_RIGHT            = 0x1E  # K30 (stock dx=-1)
KEY_UP               = 0x1F  # K31 (stock dy=+1)
KEY_OK               = 0x20  # K32

NUDGE_SOFT_LIMIT     = 50    # +/- 5.0 mm (+/- 50 * 0.1 mm)
DEFAULT_REWIND_CNT   = 8
DEFAULT_TIEIN_CNT    = 8
DEFAULT_TIEIN_TIER   = 8

# USB-to-RAM Custom Sewing Patterns (High SRAM above Diag 0x0001E810..0x0001E83F, < 0x00020000)
ADDR_SEWPAT_CTRL       = 0x0001E840  # 48 B control block (magic-tagged)
ADDR_SEWPAT_MAGIC      = 0x0001E840  # u32 0x53455731 ("SEW1")
ADDR_SEWPAT_VER        = 0x0001E844  # u8  version (1)
ADDR_SEWPAT_COUNT      = 0x0001E845  # u8  pattern_count (1..16)
ADDR_SEWPAT_ACTIVE     = 0x0001E846  # u8  0xFF=stock, 0..15=active custom index on #150
ADDR_SEWPAT_CURSOR     = 0x0001E847  # u8  selector UI cursor (0..15)
ADDR_SEWPAT_SLEW_B     = 0x0001E848  # u8  active_slew_bight (clamped 0..56)
ADDR_SEWPAT_SLEW_F     = 0x0001E849  # u8  active_slew_feed (clamped 0..100)
ADDR_SEWPAT_MAX_BIGHT  = 0x0001E84A  # u8  active_max_abs_bight (0..28)
ADDR_SEWPAT_LAST_ERR   = 0x0001E84B  # u8  last validation/USB error code
ADDR_SEWPAT_TOTAL_LEN  = 0x0001E84C  # u32 validated bank payload size (<= 6032)
ADDR_SEWPAT_BANK       = 0x0001E870  # 6,032 B SEWMOD.BIN bank (0x0001E870..0x0001FFFF)
SEWPAT_BANK_MAX_BYTES  = 6032        # 0x00020000 - 0x0001E870
SEWPAT_STAGING_BUF     = 0x00003000  # 6,032 B staging inside unused emb filename sort buffer
SEWPAT_STAGING_EOF     = 0x00004790  # 1-byte overflow probe (SEWPAT_STAGING_BUF + 6032)
SEWPAT_MAGIC           = 0x53455731  # "SEW1"
SEWPAT_VERSION         = 1
SEWPAT_MAX_PATTERNS    = 16
SEWPAT_MAX_STITCHES    = 250
CRC32_POLY_REV         = 0xEDB88320

# Sewing custom pattern hooks, RAM slot & safety globals
ADDR_SEW_STITCH_LOAD   = 0xFFE764B1  # svc_ffe764b1(ushort stitch_num)
STOCK_SEW_LOAD_BYTES   = bytes.fromhex("60809089")  # SUB #8, SP; MOV.W R1, 6[SP]
ADDR_SEW_LOAD_RET      = 0xFFE764B5
ADDR_SEW_SLEW_CALC     = 0xFFE7C71C  # svc_ffe7c71c(ushort internal_id)
STOCK_SEW_SLEW_BYTES   = bytes.fromhex("60c09109")  # SUB #0xc, SP; MOV.W R1, 0xa[SP]
ADDR_SEW_SLEW_RET_NORM = 0xFFE7C720
ADDR_SEW_SLEW_MERGE    = 0xFFE7C7C5  # SLEIGH-verified merge: MOV.B 6[SP], R1; BSR.W 0xffe7c532
ADDR_STITCH_PTR_150    = 0x0001CA24  # DAT_0001c74c[182] (#150 -> ID 182 = 0xB6)
STOCK_STITCH_150_PTR   = 0xFFE071B9  # Stock #150 header in ROM
SEW_CUSTOM_SLOT_NUM    = 150
SEW_CUSTOM_INTERNAL_ID = 182
ADDR_SEW_FLAGS_1EF0    = 0x00001EF0  # bit 3 (0x08) = sewing stepper busy
ADDR_SEW_FLAGS_1ED9    = 0x00001ED9  # bits 0..1 (0x03) = active tie-off / cut cycle
ADDR_SEW_FLAGS_1EDA    = 0x00001EDA  # bit 1 (0x02) = Twin Needle, bit 2 (0x04) = Straight Plate
ADDR_SEW_TWIN_IDX      = 0x00001EFA  # Twin needle size index 0..5
ADDR_SEW_TWIN_TBL      = 0x0001C6C4  # [54, 50, 45, 40, 30, 10] tenths of mm

# FatFs & Renesas USB Host routines (verified in decompiled/05 & 08)
ADDR_FATFS_MOUNT       = 0xFFE91F2E  # sys_fs_ffe91f2e(drv=R1, fs_ptr=R2)
ADDR_FATFS_OPEN        = 0xFFE91F77  # sys_fs_ffe91f77(FIL*=R1, wpath=R2, mode=R3) -> R1=FRESULT
ADDR_FATFS_READ        = 0xFFE9218B  # sys_fs_ffe9218b(FIL*=R1, buf=R2, len=R3, *br=R4) -> R1=FRESULT
ADDR_FATFS_CLOSE       = 0xFFE92736  # sys_fs_ffe92736(FIL*=R1) -> R1=FRESULT
ADDR_FATFS_WORK        = 0x0000F8D8  # FATFS FatFs[0]
ADDR_FATFS_MOUNT_PTR   = 0x00002728  # FATFS* active mount pointer
ADDR_FATFS_FIL         = 0x00012614  # FIL handle (idle in Sewing Mode)
ADDR_USB_MSC_DISCONN   = 0x0001D040  # u16: 0 = USB MSC ready, 0xFFFF = detached
ADDR_USB_TASK_SYS_FS   = 0xFFE8FC1D  # sys_fs_ffe8fc1d()
ADDR_USB_TASK_MSC      = 0xFFEC7FFC  # usb_drv_ffec7ffc()
ADDR_USB_TASK_APP      = 0xFFEB70F7  # usb_drv_ffeb70f7()
ADDR_USB_CHECK_INIT    = 0xFFEBFA9C  # usb_drv_ffebfa9c()
ADDR_USB_ALT_IDLE      = 0xFFEBA02F  # usb_drv_ffeba02f(0)
ADDR_DELAY_MS          = 0xFFE6C24F  # sew_hw_ffe6c24f(ms)
ADDR_SEW_EXIT_SET      = 0xFFE9511A  # sys_fs_ffe9511a() -> exit Mode 4 & draw Mode 1/2
KEY_ALT                = 0x12        # K18 ('alt.') -> force fresh USB reload inside selector

# Key dispatch table hooks that bypass DAT_00013010 & 2 on stock firmware by calling emb_ui_ffeb3907()
# (28 4-byte table pointers across scr=0x1c/0x1d/0x1e -> 13 unique handlers; 0 stock code bytes overwritten)
UNHOMED_KEY_HOOKS = [
    # (key_table_entry_addr, label_suffix, expected_stock_handler, description)
    (0xFFE4B6C0, "stitch_minus", 0xFFE9C652, "scr=0x1c K13 Stitch-"),
    (0xFFE4B6C4, "stitch_plus",  0xFFE9BE77, "scr=0x1c K14 Stitch+"),
    (0xFFE4B6C8, "color_minus",  0xFFE9D92C, "scr=0x1c K15 Color-"),
    (0xFFE4B6CC, "color_plus",   0xFFE9DA53, "scr=0x1c K16 Color+"),
    (0xFFE4B6F4, "mirror_x",     0xFFEAE34F, "scr=0x1c K26 Mirror X"),
    (0xFFE4B6F8, "mirror_y",     0xFFEAE47F, "scr=0x1c K27 Mirror Y"),
    (0xFFE4B6FC, "dpad_k28",     0xFFEAE020, "scr=0x1c K28 D-pad"),
    (0xFFE4B700, "dpad_k29",     0xFFEADDC2, "scr=0x1c K29 D-pad"),
    (0xFFE4B704, "dpad_k30",     0xFFEAE14E, "scr=0x1c K30 D-pad"),
    (0xFFE4B708, "dpad_k31",     0xFFEADEF2, "scr=0x1c K31 D-pad"),
    (0xFFE4B714, "baste",        0xFFEB1B37, "scr=0x1c K34 Baste"),
    (0xFFE4B778, "trace_cw",     0xFFEB2A1E, "scr=0x1d K11 Trace CW"),
    (0xFFE4B77C, "trace_ccw",    0xFFEB293A, "scr=0x1d K12 Trace CCW"),
    (0xFFE4B780, "baste",        0xFFEB1B37, "scr=0x1d K13 Baste"),
    (0xFFE4B784, "baste",        0xFFEB1B37, "scr=0x1d K14 Baste"),
    (0xFFE4B7B4, "mirror_x",     0xFFEAE34F, "scr=0x1d K26 Mirror X"),
    (0xFFE4B7B8, "mirror_y",     0xFFEAE47F, "scr=0x1d K27 Mirror Y"),
    (0xFFE4B7BC, "dpad_k28",     0xFFEAE020, "scr=0x1d K28 D-pad"),
    (0xFFE4B7C0, "dpad_k29",     0xFFEADDC2, "scr=0x1d K29 D-pad"),
    (0xFFE4B7C4, "dpad_k30",     0xFFEAE14E, "scr=0x1d K30 D-pad"),
    (0xFFE4B7C8, "dpad_k31",     0xFFEADEF2, "scr=0x1d K31 D-pad"),
    (0xFFE4B7D4, "baste",        0xFFEB1B37, "scr=0x1d K34 Baste"),
    (0xFFE4B874, "mirror_x",     0xFFEAE34F, "scr=0x1e K26 Mirror X"),
    (0xFFE4B878, "mirror_y",     0xFFEAE47F, "scr=0x1e K27 Mirror Y"),
    (0xFFE4B87C, "dpad_k28",     0xFFEAE020, "scr=0x1e K28 D-pad"),
    (0xFFE4B880, "dpad_k29",     0xFFEADDC2, "scr=0x1e K29 D-pad"),
    (0xFFE4B884, "dpad_k30",     0xFFEAE14E, "scr=0x1e K30 D-pad"),
    (0xFFE4B888, "dpad_k31",     0xFFEADEF2, "scr=0x1e K31 D-pad"),
]

# K19 (Set) opens scr=0x01 safely during lockout without calling emb_ui_ffeb3907()
K19_SET_HOOKS = [
    (0xFFE4B6D8, "scr=0x1c K19 Set"),
    (0xFFE4B798, "scr=0x1d K19 Set"),
    (0xFFE4B858, "scr=0x1e K19 Set"),
]


def generate_const_accel_table_a(
    f_start: float, f_max: float, n: int = NUM_RAMP_STEPS, power: float = DEFAULT_RAMP_POWER
) -> tuple[list[int], int, int]:
    """
    Generate Option A power-law shaped Table A timer compare-match values:
      f_k = sqrt(f_start^2 + (f_max^2 - f_start^2) * (k / (n - 1))^power)
      T_k = round(12_000_000 / f_k) - 1
    with matching hold (T_0) and start (2*(T_0 + 1) - 1) reload values.
    """
    if not (0.0 < f_start < f_max):
        raise ValueError(f"Invalid frequency range: f_start={f_start}, f_max={f_max}")
    if power <= 0.0:
        raise ValueError(f"Invalid ramp exponent: power={power} (must be > 0)")
    f_s2 = f_start * f_start
    f_m2 = f_max * f_max
    ramp = []
    for k in range(n):
        frac = (k / (n - 1)) ** power
        f_k = math.sqrt(f_s2 + (f_m2 - f_s2) * frac)
        t_k = round(PCLK_DIV4 / f_k) - 1
        ramp.append(t_k)

    hold = ramp[0]
    start = 2 * (ramp[0] + 1) - 1

    # Build-time bounds & strict monotonicity assertions
    for idx, val in enumerate(ramp):
        if not (0 < val <= 0xFFFF):
            raise ValueError(f"16-bit timer bound failed at step {idx}: T_{idx}={val} (must be 1..65535)")
    for idx in range(len(ramp) - 1):
        if not (ramp[idx] > ramp[idx + 1]):
            raise ValueError(
                f"Table A not strictly monotonically decreasing at step {idx}: "
                f"T_{idx}={ramp[idx]} <= T_{idx+1}={ramp[idx+1]}"
            )
    if not (0 < hold <= 0xFFFF):
        raise ValueError(f"16-bit bound failed for hold={hold}")
    if not (0 < start <= 0xFFFF):
        raise ValueError(f"16-bit bound failed for start={start} (f_start={f_start} Hz too low for 16-bit MTU)")

    return ramp, hold, start


def compute_move_duration_ms(ramp: list[int], start: int, hold: int, mm: float) -> float:
    """
    Compute exact real-ISR move duration (ms) for M = round(mm * 40) microsteps:
      1 start pulse + 14 accel[0..13] + (M - 27) cruise[13] + 12 decel[T12..T2, T0] + 1 hold.
    """
    steps = round(mm * MICROSTEPS_PER_MM)
    accel_cycles = sum(t + 1 for t in ramp)
    decel_cycles = sum(ramp[k] + 1 for k in range(len(ramp) - 2, 1, -1)) + (ramp[0] + 1)
    cruise_steps = max(0, steps - (2 * len(ramp) - 1))
    total_cycles = (start + 1) + accel_cycles + cruise_steps * (ramp[-1] + 1) + decel_cycles + (hold + 1)
    return (total_cycles / PCLK_DIV4) * 1000.0


def compute_profile_metrics(ramp: list[int], start: int, hold: int) -> dict:
    """Compute step frequencies, accel intervals, asymmetric T2->T0 braking, and real-ISR 10 mm duration."""
    freqs = [PCLK_DIV4 / (t + 1) for t in ramp]
    df = [freqs[k + 1] - freqs[k] for k in range(len(freqs) - 1)]
    accels = [0.5 * (freqs[k + 1] ** 2 - freqs[k] ** 2) for k in range(len(freqs) - 1)]
    df_20 = freqs[2] - freqs[0]
    a_20 = 0.5 * (freqs[2] ** 2 - freqs[0] ** 2)
    accel_ms = (sum(t + 1 for t in ramp) / PCLK_DIV4) * 1000.0
    decel_cycles = sum(ramp[k] + 1 for k in range(len(ramp) - 2, 1, -1)) + (ramp[0] + 1)
    decel_ms = (decel_cycles / PCLK_DIV4) * 1000.0
    dur_10mm_ms = compute_move_duration_ms(ramp, start, hold, 10.0)
    return {
        "ramp": ramp,
        "start": start,
        "hold": hold,
        "freqs": freqs,
        "df": df,
        "accels": accels,
        "df_20": df_20,
        "a_20": a_20,
        "accel_ms": accel_ms,
        "decel_ms": decel_ms,
        "dur_10mm_ms": dur_10mm_ms,
    }


def validate_table_a_dynamics(ramp: list[int], start: int, hold: int, allow_unsafe: bool) -> dict:
    """Assert launch (T0->T1) and asymmetric ISR braking (T2->T0) remain strictly below stock limits."""
    stock_m = compute_profile_metrics(STOCK_TABLE_A, STOCK_START, STOCK_HOLD)
    mod_m = compute_profile_metrics(ramp, start, hold)
    issues = []
    if mod_m["df"][0] >= stock_m["df"][0] or mod_m["accels"][0] >= stock_m["accels"][0]:
        issues.append(
            f"Launch step T0->T1 (+{mod_m['df'][0]:.1f} Hz, {mod_m['accels'][0]/1000:.1f}k) "
            f"exceeds stock (+{stock_m['df'][0]:.1f} Hz, {stock_m['accels'][0]/1000:.1f}k)"
        )
    if mod_m["a_20"] >= stock_m["a_20"]:
        issues.append(
            f"Asymmetric ISR braking T2->T0 (-{mod_m['df_20']:.1f} Hz, {mod_m['a_20']/1000:.1f}k) "
            f"exceeds stock (-{stock_m['df_20']:.1f} Hz, {stock_m['a_20']/1000:.1f}k)"
        )
    if issues:
        msg = "WARNING: Table A dynamics check:\n  " + "\n  ".join(issues)
        if not allow_unsafe:
            raise ValueError(msg + "\nUse shaped --ramp-power >= 1.25 (or pass --allow-unsafe-tiers to override).")
        print(msg, file=sys.stderr)
    return mod_m


def motor_speed_edges(tier: int, rom_data: bytes) -> float:
    """
    Exact main-motor regulated speed (encoder edges per 4-CMT1 window) in embroidery mode
    from sew_hw_ffe72bc6 (tier < 8, period PID) and sew_hw_ffe72fd1 (tier >= 8, pulse PID).
    """
    if tier < 8:
        period_val = struct.unpack_from("<b", rom_data, ADDR_PID_PERIOD_TBL - FLASH_BASE + tier)[0]
        if period_val <= 0:
            raise ValueError(f"Invalid PID period table value {period_val} for tier {tier}")
        return K_EDGES_PER_WIN / float(period_val)
    pulse_val = struct.unpack_from("<b", rom_data, ADDR_PID_PULSE_TBL - FLASH_BASE + tier)[0]
    return float(-pulse_val)


def evaluate_motor_tier_safety(
    ramp: list[int], start: int, hold: int, tiers: list[int], rom_data: bytes
) -> list[dict]:
    """Evaluate Table A continuous-stitch safety margin for buckets idx[1..5]."""
    results = []
    for idx, mm, label in TABLE_A_STITCH_BUCKETS:
        t_stock = compute_move_duration_ms(STOCK_TABLE_A, STOCK_START, STOCK_HOLD, mm)
        t_mod = compute_move_duration_ms(ramp, start, hold, mm)
        ratio = t_mod / t_stock
        s_stock = motor_speed_edges(STOCK_MOTOR_TIERS[idx], rom_data)
        s_mod = motor_speed_edges(tiers[idx], rom_data)
        margin = s_stock / (s_mod * ratio)
        safe_candidates = [t for t in range(1, 36) if motor_speed_edges(t, rom_data) <= s_stock / ratio]
        max_safe_tier = max(safe_candidates) if safe_candidates else 1
        results.append({
            "idx": idx,
            "mm": mm,
            "label": label,
            "stock_tier": STOCK_MOTOR_TIERS[idx],
            "mod_tier": tiers[idx],
            "s_stock": s_stock,
            "s_mod": s_mod,
            "t_stock": t_stock,
            "t_mod": t_mod,
            "ratio": ratio,
            "margin": margin,
            "max_safe_tier": max_safe_tier,
        })
    return results


def evaluate_idx0_floor_safety(
    ramp: list[int], start: int, hold: int, tiers: list[int], rom_data: bytes
) -> dict:
    """
    Verify idx[0] (0xFFE49A2F, command 0x40 floor).
    ROM audit proves sys_fs_ffe9a062 and emb_vp3_ffe9d676 never return idx[0], so worst-case
    physical bound is keeping tiers[0] < tiers[1] and <= 12.7 mm needle window vs stock idx[1]=8.
    """
    t_stock = compute_move_duration_ms(STOCK_TABLE_A, STOCK_START, STOCK_HOLD, 12.7)
    t_mod = compute_move_duration_ms(ramp, start, hold, 12.7)
    ratio = t_mod / t_stock
    s_ref = motor_speed_edges(STOCK_MOTOR_TIERS[1], rom_data)  # worst-case Table A stitch bucket idx[1]=8
    s_mod0 = motor_speed_edges(tiers[0], rom_data)
    margin_12_7 = s_ref / (s_mod0 * ratio)
    return {
        "tier": tiers[0],
        "s_mod": s_mod0,
        "ratio": ratio,
        "margin_12_7": margin_12_7,
    }


def recommend_motor_tiers(ramp: list[int], start: int, hold: int, rom_data: bytes) -> list[int]:
    """Compute conservative strictly-increasing 12-byte tiers preserving {8, 11, 20} and stock idx[6..11]."""
    stock_tail = list(STOCK_MOTOR_TIERS[6:])  # [20, 23, 25, 27, 30, 35]
    # Maximum safe tier per bucket idx[1..5]
    max_safe = []
    for idx, mm, _ in TABLE_A_STITCH_BUCKETS:
        t_stock = compute_move_duration_ms(STOCK_TABLE_A, STOCK_START, STOCK_HOLD, mm)
        t_mod = compute_move_duration_ms(ramp, start, hold, mm)
        req_s = motor_speed_edges(STOCK_MOTOR_TIERS[idx], rom_data) / (t_mod / t_stock)
        cands = [t for t in range(2, 36) if motor_speed_edges(t, rom_data) <= req_s]
        max_safe.append(max(cands) if cands else 1)

    # Walk backward from idx[5]..idx[1] ensuring strict monotonicity, keeping idx[5] < 20
    rec_1_5 = list(max_safe)
    upper = stock_tail[0]
    for i in range(len(rec_1_5) - 1, -1, -1):
        rec_1_5[i] = min(rec_1_5[i], upper - 1)
        upper = rec_1_5[i]
    t0 = max(1, rec_1_5[0] - 1)
    return [t0] + rec_1_5 + stock_tail


def validate_motor_tiers(
    tiers: list[int], ramp: list[int], start: int, hold: int, rom_data: bytes, allow_unsafe: bool
) -> tuple[list[dict], dict]:
    """Validate structural invariants, runtime literal presence, and PID timing safety for idx[0..5]."""
    if len(tiers) != 12:
        raise ValueError(f"--motor-tiers must have exactly 12 integers, got {len(tiers)}: {tiers}")
    for i, t in enumerate(tiers):
        if not (1 <= t <= 35):
            raise ValueError(f"Motor tier[{i}]={t} out of valid ROM range 1..35")
    for i in range(len(tiers) - 1):
        if not (tiers[i] < tiers[i + 1]):
            raise ValueError(f"Motor tiers must be strictly increasing & unique: {tiers}")
    missing_lit = [lit for lit in REQUIRED_SPEED_LITERALS if lit not in tiers]
    if missing_lit:
        raise ValueError(
            f"Motor tiers {tiers} omit required runtime emb_ui_ffea84fa() literal(s) {missing_lit} "
            f"(hardcoded calls in stock ROM pass 8, 11, 20 and fail silently if missing!)"
        )

    idx0_info = evaluate_idx0_floor_safety(ramp, start, hold, tiers, rom_data)
    safety = evaluate_motor_tier_safety(ramp, start, hold, tiers, rom_data)
    unsafe = [s for s in safety if s["margin"] < 1.0]
    if idx0_info["margin_12_7"] < 1.0:
        unsafe.insert(0, {
            "idx": 0,
            "label": "floor/@12.7mm",
            "mod_tier": idx0_info["tier"],
            "s_mod": idx0_info["s_mod"],
            "ratio": idx0_info["ratio"],
            "margin": idx0_info["margin_12_7"],
            "max_safe_tier": tiers[1] - 1,
        })
    if unsafe:
        lines = [
            "WARNING: Motor tier safety margin < 1.000 on continuous long stitch bucket(s):",
        ]
        for s in unsafe:
            lines.append(
                f"  idx[{s['idx']}] ({s['label']}): tier={s['mod_tier']} (S={s['s_mod']:.2f}), "
                f"move ratio={s['ratio']:.3f}x -> safety={s['margin']:.3f}x < 1.000 "
                f"(max safe tier={s['max_safe_tier']})"
            )
        msg = "\n".join(lines)
        if not allow_unsafe:
            raise ValueError(msg + "\nRefusing build without --allow-unsafe-tiers.")
        print(msg, file=sys.stderr)
    return safety, idx0_info


def find_matching_preset(f_start: float, f_max: float, power: float = DEFAULT_RAMP_POWER) -> str | None:
    if not math.isclose(power, DEFAULT_RAMP_POWER, abs_tol=1e-6):
        return None
    for name, cfg in PRESETS.items():
        if math.isclose(f_start, cfg["f_start"], abs_tol=1e-6) and math.isclose(f_max, cfg["f_max"], abs_tol=1e-6):
            return name
    return None


def print_comparison(rom_data: bytes, custom_profile: tuple[str, list[int], int, int, list[int]] | None = None):
    """Print detailed real-ISR comparison table across Stock, Prior p=1.0 2965, Shaped 2965, and Shaped 2600."""
    p10_2965_ramp, p10_2965_hold, p10_2965_start = generate_const_accel_table_a(820.0, 2965.0, power=1.0)
    sh_2965_ramp,  sh_2965_hold,  sh_2965_start  = generate_const_accel_table_a(820.0, 2965.0, power=DEFAULT_RAMP_POWER)
    sh_2600_ramp,  sh_2600_hold,  sh_2600_start  = generate_const_accel_table_a(820.0, 2600.0, power=DEFAULT_RAMP_POWER)

    profiles = [
        ("Stock",           STOCK_TABLE_A,  STOCK_START,    STOCK_HOLD,    list(STOCK_MOTOR_TIERS)),
        ("Prior p=1.0 2965", p10_2965_ramp, p10_2965_start, p10_2965_hold, PRESETS["default"]["motor_tiers"]),
        ("Shaped 2965",     sh_2965_ramp,   sh_2965_start,  sh_2965_hold,  PRESETS["default"]["motor_tiers"]),
        ("Shaped 2600",     sh_2600_ramp,   sh_2600_start,  sh_2600_hold,  PRESETS["conservative"]["motor_tiers"]),
    ]
    if custom_profile is not None:
        profiles.append(custom_profile)

    metrics = [(name, compute_profile_metrics(r, s, h), tiers) for name, r, s, h, tiers in profiles]
    stock_10mm = metrics[0][1]["dur_10mm_ms"]

    print("\n=== Table A Step-by-Step Comparison (T_k reload & f_k = 12e6 / (T_k + 1) Hz) ===")
    hdr = f"{'k':>2} | " + " | ".join(f"{name:^16}" for name, _, _ in metrics)
    print(hdr)
    print("-" * len(hdr))
    for k in range(NUM_RAMP_STEPS):
        cols = []
        for _, m, _ in metrics:
            cols.append(f"{m['ramp'][k]:5d} ({m['freqs'][k]:6.1f}) ")
        print(f"{k:2d} | " + " | ".join(cols))
    start_cols = [f"h={m['hold']:5d},s={m['start']:5d}" for _, m, _ in metrics]
    print("H/S| " + " | ".join(f"{c:>16}" for c in start_cols))

    print("\n=== Step-to-Step Delta f (Hz), Peak Accel & Asymmetric ISR Braking T2->T0 (ksteps/s^2) ===")
    hdr2 = f"{'Int':>5} | " + " | ".join(f"{name:^20}" for name, _, _ in metrics)
    print(hdr2)
    print("-" * len(hdr2))
    for k in range(NUM_RAMP_STEPS - 1):
        cols = []
        for _, m, _ in metrics:
            cols.append(f"+{m['df'][k]:5.1f} Hz ({m['accels'][k]/1000.0:5.1f}k)")
        print(f"{k:2d}->{k+1:<2d} | " + " | ".join(cols))
    t20_cols = [f"-{m['df_20']:5.1f} Hz ({m['a_20']/1000.0:5.1f}k)" for _, m, _ in metrics]
    print("T2->0 | " + " | ".join(t20_cols))

    print("\n=== Real-ISR Summary Metrics (1 start + 14 accel + 373 cruise + 12 decel[T12..T2,T0] + hold = 10 mm) ===")
    print(
        f"{'Profile':<16} | {'f_0->f_13':>11} | {'df_0 (Hz)':>9} | {'T2->T0 (k/s2)':>13} | {'a_max':>6} | "
        f"{'Accel':>6} | {'Decel':>6} | {'10mm ms':>8} | {'vs Stock':>9} | {'Min PID (idx0..5)':>17}"
    )
    print("-" * 129)
    for name, m, tiers in metrics:
        a_max = max(m["accels"]) / 1000.0
        delta_10 = m["dur_10mm_ms"] - stock_10mm
        safety = evaluate_motor_tier_safety(m["ramp"], m["start"], m["hold"], tiers, rom_data)
        idx0_s = evaluate_idx0_floor_safety(m["ramp"], m["start"], m["hold"], tiers, rom_data)
        min_margin = min([idx0_s["margin_12_7"]] + [s["margin"] for s in safety])
        lits_ok = all(lit in tiers for lit in REQUIRED_SPEED_LITERALS)
        safe_str = f"{min_margin:5.3f}x" + ("" if lits_ok else " (NO8/20!)")
        print(
            f"{name:<16} | {m['freqs'][0]:4.0f}->{m['freqs'][-1]:<6.0f} | {m['df'][0]:+9.1f} | "
            f"{m['a_20']/1000.0:12.1f}k | {a_max:5.1f}k | {m['accel_ms']:5.2f} | {m['decel_ms']:5.2f} | "
            f"{m['dur_10mm_ms']:8.2f} | {delta_10:+8.2f}ms | {safe_str:>17}"
        )
    print()


class RxAsm:
    """Minimal, exact Renesas RXv1 little-endian assembler with label resolution."""

    def __init__(self, base_addr: int):
        self.base = base_addr
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, int, str, int]] = []  # (offset, pc, target_label, width_bytes)

    def pc(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str):
        if name in self.labels:
            raise ValueError(f"Duplicate label: {name}")
        self.labels[name] = self.pc()

    def emit(self, raw: bytes):
        self.buf.extend(raw)

    def align(self, n: int):
        while (self.pc() % n) != 0:
            self.buf.append(0)

    def rts(self):
        self.emit(bytes([0x02]))

    def nop(self):
        self.emit(bytes([0x03]))

    def pushm(self, r_lo: int, r_hi: int):
        assert 1 <= r_lo < r_hi <= 15
        self.emit(bytes([0x6E, (r_lo << 4) | r_hi]))

    def popm(self, r_lo: int, r_hi: int):
        assert 1 <= r_lo < r_hi <= 15
        self.emit(bytes([0x6F, (r_lo << 4) | r_hi]))

    def mov_imm4(self, val: int, rd: int):
        assert 0 <= val <= 15 and 0 <= rd <= 15
        self.emit(bytes([0x66, (val << 4) | rd]))

    def mov_uimm8(self, val: int, rd: int):
        assert 0 <= val <= 255 and 0 <= rd <= 15
        self.emit(bytes([0x75, 0x40 | rd, val]))

    def mov_imm32(self, val: int, rd: int):
        assert 0 <= rd <= 15
        self.emit(bytes([0xFB, (rd << 4) | 0x02]) + struct.pack("<I", val & 0xFFFFFFFF))

    def mov_label32(self, lbl: str, rd: int):
        assert 0 <= rd <= 15
        self.emit(bytes([0xFB, (rd << 4) | 0x02]))
        self.fixups.append((len(self.buf), 0, lbl, 4))  # absolute 32-bit address
        self.emit(b"\x00\x00\x00\x00")

    def mov_reg(self, rs: int, rd: int):
        self.emit(bytes([0xEF, (rs << 4) | rd]))

    def mov_l_ind(self, rs_ptr: int, rd: int):
        # MOV.L [Rs_ptr], Rd
        assert 0 <= rs_ptr <= 15 and 0 <= rd <= 15
        self.emit(bytes([0xEC, (rs_ptr << 4) | rd]))

    def mov_l_ind_sp(self, rd: int):
        # MOV.L [SP], Rd
        assert 0 <= rd <= 15
        self.emit(bytes([0xEC, rd]))

    def mov_l_disp_ind(self, disp_bytes: int, rs_ptr: int, rd: int):
        # MOV.L disp8[Rs_ptr], Rd  (disp must be 0..1020 and multiple of 4)
        assert 0 <= rs_ptr <= 15 and 0 <= rd <= 15
        assert 0 <= disp_bytes <= 1020 and (disp_bytes % 4) == 0
        self.emit(bytes([0xED, (rs_ptr << 4) | rd, disp_bytes // 4]))

    def mov_l_to_disp_ind(self, rs: int, disp_bytes: int, rd_ptr: int):
        # MOV.L Rs, disp8[Rd_ptr]  (disp must be 0..1020 and multiple of 4)
        assert 0 <= rs <= 15 and 0 <= rd_ptr <= 15
        assert 0 <= disp_bytes <= 1020 and (disp_bytes % 4) == 0
        self.emit(bytes([0xE7, (rd_ptr << 4) | rs, disp_bytes // 4]))

    def mov_l_imm32_ind(self, val: int, rd_ptr: int):
        # MOV.L #imm32, [Rd_ptr] -> F8 <rd_ptr:2> <imm32_le>
        assert 0 <= rd_ptr <= 15
        self.emit(bytes([0xF8, (rd_ptr << 4) | 0x02]) + struct.pack("<I", val & 0xFFFFFFFF))

    def mov_l_to_ind(self, rs: int, rd_ptr: int):
        # MOV.L Rs, [Rd_ptr]
        self.emit(bytes([0xE3, (rd_ptr << 4) | rs]))

    def mov_w_ind(self, rs_ptr: int, rd: int):
        # MOV.W [Rs_ptr], Rd (sign-extended 16 -> 32)
        self.emit(bytes([0xDC, (rs_ptr << 4) | rd]))

    def movu_w_ind(self, rs_ptr: int, rd: int):
        # MOVU.W [Rs_ptr], Rd (zero-extended 16 -> 32)
        self.emit(bytes([0x5C, (rs_ptr << 4) | rd]))

    def movu_w_disp_ind(self, disp_bytes: int, rs_ptr: int, rd: int):
        # MOVU.W disp8[Rs_ptr], Rd  (disp 0..510 even)
        assert 0 <= rs_ptr <= 15 and 0 <= rd <= 15
        assert 0 <= disp_bytes <= 510 and (disp_bytes % 2) == 0
        self.emit(bytes([0x5D, (rs_ptr << 4) | rd, disp_bytes // 2]))

    def mov_w_disp_ind(self, disp_bytes: int, rs_ptr: int, rd: int):
        # MOV.W disp8[Rs_ptr], Rd (sign-extended 16 -> 32; disp 0..510 even)
        assert 0 <= rs_ptr <= 15 and 0 <= rd <= 15
        assert 0 <= disp_bytes <= 510 and (disp_bytes % 2) == 0
        self.emit(bytes([0xDD, (rs_ptr << 4) | rd, disp_bytes // 2]))

    def movu_w_reg(self, rs: int, rd: int):
        # MOVU.W Rs, Rd (zero-extended 16 -> 32)
        assert 0 <= rs <= 15 and 0 <= rd <= 15
        self.emit(bytes([0x5F, (rs << 4) | rd]))

    def mov_w_to_ind(self, rs: int, rd_ptr: int):
        # MOV.W Rs, [Rd_ptr]
        self.emit(bytes([0xD3, (rd_ptr << 4) | rs]))

    def mov_w_to_disp_ind(self, rs: int, disp_bytes: int, rd_ptr: int):
        # MOV.W Rs, disp8[Rd_ptr]  (disp 0..510 even)
        assert 0 <= rs <= 15 and 0 <= rd_ptr <= 15
        assert 0 <= disp_bytes <= 510 and (disp_bytes % 2) == 0
        self.emit(bytes([0xD7, (rd_ptr << 4) | rs, disp_bytes // 2]))

    def mov_b_ind(self, rs_ptr: int, rd: int):
        # MOV.B [Rs_ptr], Rd (sign-extended 8 -> 32)
        assert 0 <= rs_ptr <= 15 and 0 <= rd <= 15
        self.emit(bytes([0xCC, (rs_ptr << 4) | rd]))

    def mov_b_disp_ind(self, disp_bytes: int, rs_ptr: int, rd: int):
        # MOV.B disp8[Rs_ptr], Rd (sign-extended 8 -> 32; disp 0..255)
        assert 0 <= rs_ptr <= 15 and 0 <= rd <= 15 and 0 <= disp_bytes <= 255
        self.emit(bytes([0xCD, (rs_ptr << 4) | rd, disp_bytes]))

    def mov_b_reg(self, rs: int, rd: int):
        # MOV.B Rs, Rd (sign-extended 8 -> 32)
        assert 0 <= rs <= 15 and 0 <= rd <= 15
        self.emit(bytes([0xCF, (rs << 4) | rd]))

    def movu_b_ind(self, rs_ptr: int, rd: int):
        # MOVU.B [Rs_ptr], Rd
        self.emit(bytes([0x58, (rs_ptr << 4) | rd]))

    def movu_b_disp_ind(self, disp_bytes: int, rs_ptr: int, rd: int):
        # MOVU.B disp8[Rs_ptr], Rd  (disp 0..255)
        assert 0 <= rs_ptr <= 15 and 0 <= rd <= 15 and 0 <= disp_bytes <= 255
        self.emit(bytes([0x59, (rs_ptr << 4) | rd, disp_bytes]))

    def movu_b_reg(self, rs: int, rd: int):
        # MOVU.B Rs, Rd
        self.emit(bytes([0x5B, (rs << 4) | rd]))

    def mov_b_to_ind(self, rs: int, rd_ptr: int):
        # MOV.B Rs, [Rd_ptr]
        self.emit(bytes([0xC3, (rd_ptr << 4) | rs]))

    def mov_b_to_disp_ind(self, rs: int, disp_bytes: int, rd_ptr: int):
        # MOV.B Rs, disp8[Rd_ptr]  (disp 0..255)
        assert 0 <= rs <= 15 and 0 <= rd_ptr <= 15 and 0 <= disp_bytes <= 255
        self.emit(bytes([0xC7, (rd_ptr << 4) | rs, disp_bytes]))

    def mov_b_imm_ind(self, val: int, rd_ptr: int):
        # MOV.B #imm8, [Rd_ptr]
        assert 0 <= rd_ptr <= 15
        self.emit(bytes([0xF8, (rd_ptr << 4) | 0x04, val & 0xFF]))

    def shlr_imm(self, imm: int, rd: int):
        # SHLR #imm4, Rd (0..15)
        assert 0 <= imm <= 15 and 0 <= rd <= 15
        self.emit(bytes([0x68, (imm << 4) | rd]))

    def shll_imm(self, imm: int, rd: int):
        # SHLL #imm4, Rd (0..15)
        assert 0 <= imm <= 15 and 0 <= rd <= 15
        self.emit(bytes([0x6C, (imm << 4) | rd]))

    def rotl_imm(self, imm: int, rd: int):
        # ROTL #imm4, Rd (0..15)
        assert 0 <= imm <= 15 and 0 <= rd <= 15
        self.emit(bytes([0xFD, 0x6E, (imm << 4) | rd]))

    def or_reg(self, rs: int, rd: int):
        # OR Rs, Rd
        self.emit(bytes([0x57, (rs << 4) | rd]))

    def and_reg(self, rs: int, rd: int):
        # AND Rs, Rd
        assert 0 <= rs <= 15 and 0 <= rd <= 15
        self.emit(bytes([0x53, (rs << 4) | rd]))

    def and_imm32(self, val: int, rd: int):
        # AND #imm32, Rd
        assert 0 <= rd <= 15
        self.emit(bytes([0x74, 0x20 | rd]) + struct.pack("<I", val & 0xFFFFFFFF))

    def xor_reg(self, rs: int, rd: int):
        # XOR Rs, Rd
        self.emit(bytes([0xFC, 0x37, (rs << 4) | rd]))

    def mul_reg(self, rs: int, rd: int):
        # MUL Rs, Rd (Rd *= Rs, low 32 bits)
        assert 0 <= rs <= 15 and 0 <= rd <= 15
        self.emit(bytes([0x4F, (rs << 4) | rd]))

    def div_reg(self, rs: int, rd: int):
        # DIV Rs, Rd (signed Rd /= Rs)
        assert 0 <= rs <= 15 and 0 <= rd <= 15
        self.emit(bytes([0xFC, 0x23, (rs << 4) | rd]))

    def divu_reg(self, rs: int, rd: int):
        # DIVU Rs, Rd (unsigned Rd /= Rs)
        assert 0 <= rs <= 15 and 0 <= rd <= 15
        self.emit(bytes([0xFC, 0x27, (rs << 4) | rd]))

    def btst_imm(self, bit: int, rd: int):
        # BTST #imm5, Rd
        assert 0 <= bit <= 31 and 0 <= rd <= 15
        self.emit(bytes([0x7C | ((bit >> 4) & 1), ((bit & 0x0F) << 4) | rd]))

    def bset_ind(self, bit: int, rd_ptr: int):
        # BSET #imm3, [Rd_ptr].B -> F0 <rd_ptr:bit> (verified against CC-RX @ 0xFFEB014B)
        assert 0 <= bit <= 7 and 0 <= rd_ptr <= 15
        self.emit(bytes([0xF0, (rd_ptr << 4) | bit]))

    def bclr_ind(self, bit: int, rd_ptr: int):
        # BCLR #imm3, [Rd_ptr].B -> F0 <rd_ptr:(8|bit)> (verified against CC-RX @ 0xFFEB014B)
        assert 0 <= bit <= 7 and 0 <= rd_ptr <= 15
        self.emit(bytes([0xF0, (rd_ptr << 4) | 0x08 | bit]))

    def btst_ind(self, bit: int, rs_ptr: int):
        # BTST #imm3, [Rs_ptr].B -> Z=1 when bit is 0
        assert 0 <= bit <= 7 and 0 <= rs_ptr <= 15
        self.emit(bytes([0xF4, (rs_ptr << 4) | bit]))

    def and_simm8(self, simm8: int, rd: int):
        # AND #simm8, Rd  (75 2<Rd> <byte>)
        self.emit(bytes([0x75, 0x20 | rd, simm8 & 0xFF]))

    def cmp_simm8(self, val: int, rd: int):
        # CMP #simm8, Rd  (75 0<Rd> <simm8>)
        assert -128 <= val <= 127 and 0 <= rd <= 15
        self.emit(bytes([0x75, rd, val & 0xFF]))

    def cmp_uimm8(self, val: int, rd: int):
        # CMP #uimm8, Rd  (75 5<Rd> <uimm8>)
        assert 0 <= val <= 255 and 0 <= rd <= 15
        self.emit(bytes([0x75, 0x50 | rd, val]))

    def cmp_imm32(self, val: int, rd: int):
        # CMP #imm32, Rd  (74 <Rd> <imm32_le>)
        assert 0 <= rd <= 15
        self.emit(bytes([0x74, rd]) + struct.pack("<I", val & 0xFFFFFFFF))

    def cmp_reg(self, rs: int, rd: int):
        # CMP Rs, Rd (sets flags for Rd - Rs)
        self.emit(bytes([0x47, (rs << 4) | rd]))

    def add_imm4(self, val: int, rd: int):
        assert 0 <= val <= 15 and 0 <= rd <= 15
        self.emit(bytes([0x62, (val << 4) | rd]))

    def add_imm32(self, val: int, rd: int):
        # ADD #imm32, Rd, Rd
        assert 0 <= rd <= 15
        self.emit(bytes([0x70, (rd << 4) | rd]) + struct.pack("<I", val & 0xFFFFFFFF))

    def sub_imm4(self, val: int, rd: int):
        assert 0 <= val <= 15 and 0 <= rd <= 15
        self.emit(bytes([0x60, (val << 4) | rd]))

    def add_simm8_sp(self, simm8: int):
        # ADD #simm8, SP, SP
        assert -128 <= simm8 <= 127
        self.emit(bytes([0x71, 0x00, simm8 & 0xFF]))

    def add_reg(self, rs: int, rd: int):
        # ADD Rs, Rd  (Rd += Rs)
        self.emit(bytes([0x4B, (rs << 4) | rd]))

    def sub_reg(self, rs: int, rd: int):
        # SUB Rs, Rd  (Rd -= Rs)
        self.emit(bytes([0x43, (rs << 4) | rd]))

    def neg_reg(self, rs: int, rd: int):
        # NEG Rs, Rd  (Rd = -Rs)
        self.emit(bytes([0xFC, 0x07, (rs << 4) | rd]))

    def sub_sp(self, n: int):
        assert 0 <= n <= 15
        self.emit(bytes([0x60, (n << 4) | 0x0]))

    def add_sp(self, n: int):
        assert 0 <= n <= 15
        self.emit(bytes([0x62, (n << 4) | 0x0]))

    def bsr_abs(self, target_addr: int):
        disp = target_addr - self.pc()
        assert -(1 << 23) <= disp < (1 << 23)
        b = disp & 0xFFFFFF
        self.emit(bytes([0x05, b & 0xFF, (b >> 8) & 0xFF, (b >> 16) & 0xFF]))

    def bra_abs(self, target_addr: int):
        disp = target_addr - self.pc()
        assert -(1 << 23) <= disp < (1 << 23)
        b = disp & 0xFFFFFF
        self.emit(bytes([0x04, b & 0xFF, (b >> 8) & 0xFF, (b >> 16) & 0xFF]))

    def jmp_reg(self, rs: int):
        assert 0 <= rs <= 15
        self.emit(bytes([0x7F, rs]))

    def bsr_lbl(self, lbl: str):
        pc = self.pc()
        self.emit(bytes([0x05]))
        self.fixups.append((len(self.buf), pc, lbl, 3))
        self.emit(b"\x00\x00\x00")

    def _bcnd_b(self, opcode: int, lbl: str):
        pc = self.pc()
        self.emit(bytes([opcode]))
        self.fixups.append((len(self.buf), pc, lbl, 1))
        self.emit(b"\x00")

    def beq_b(self, lbl: str): self._bcnd_b(0x20, lbl)
    def bne_b(self, lbl: str): self._bcnd_b(0x21, lbl)
    def bgtu_b(self, lbl: str): self._bcnd_b(0x24, lbl)
    def bleu_b(self, lbl: str): self._bcnd_b(0x25, lbl)
    def bge_b(self, lbl: str): self._bcnd_b(0x28, lbl)
    def blt_b(self, lbl: str): self._bcnd_b(0x29, lbl)
    def bgt_b(self, lbl: str): self._bcnd_b(0x2A, lbl)
    def ble_b(self, lbl: str): self._bcnd_b(0x2B, lbl)
    def bra_b(self, lbl: str): self._bcnd_b(0x2E, lbl)

    def beq_w(self, lbl: str):
        pc = self.pc()
        self.emit(bytes([0x3A]))
        self.fixups.append((len(self.buf), pc, lbl, 2))
        self.emit(b"\x00\x00")

    def bne_w(self, lbl: str):
        pc = self.pc()
        self.emit(bytes([0x3B]))
        self.fixups.append((len(self.buf), pc, lbl, 2))
        self.emit(b"\x00\x00")

    def bra_w(self, lbl: str):
        pc = self.pc()
        self.emit(bytes([0x38]))
        self.fixups.append((len(self.buf), pc, lbl, 2))
        self.emit(b"\x00\x00")

    # Wide signed/unsigned conditional helpers (5 B: skip BRA.W on inverted 2-B short branch)
    def blt_w(self, lbl: str):
        self.emit(bytes([0x28, 0x05]))  # BGE.B +5
        self.bra_w(lbl)

    def bge_w(self, lbl: str):
        self.emit(bytes([0x29, 0x05]))  # BLT.B +5
        self.bra_w(lbl)

    def bgt_w(self, lbl: str):
        self.emit(bytes([0x2B, 0x05]))  # BLE.B +5
        self.bra_w(lbl)

    def ble_w(self, lbl: str):
        self.emit(bytes([0x2A, 0x05]))  # BGT.B +5
        self.bra_w(lbl)

    def bleu_w(self, lbl: str):
        self.emit(bytes([0x24, 0x05]))  # BGTU.B +5
        self.bra_w(lbl)

    def bgtu_w(self, lbl: str):
        self.emit(bytes([0x25, 0x05]))  # BLEU.B +5
        self.bra_w(lbl)

    def cstr(self, lbl: str, text: str):
        self.label(lbl)
        assert len(text) <= 21, f"LCD string too wide ({len(text)} chars): {text!r}"
        self.emit(text.encode("ascii") + b"\x00")

    def finalize(self) -> bytes:
        for off, pc, lbl, width in self.fixups:
            if lbl not in self.labels:
                raise KeyError(f"Undefined label: {lbl}")
            target = self.labels[lbl]
            if width == 4:
                self.buf[off : off + 4] = struct.pack("<I", target)
            elif width == 3:
                disp = (target - pc) & 0xFFFFFF
                self.buf[off : off + 3] = bytes([disp & 0xFF, (disp >> 8) & 0xFF, (disp >> 16) & 0xFF])
            elif width == 2:
                disp = target - pc
                assert -32768 <= disp <= 32767
                self.buf[off : off + 2] = struct.pack("<h", disp)
            elif width == 1:
                disp = target - pc
                assert -128 <= disp <= 127, f"8-bit branch out of range ({disp}) to {lbl}"
                self.buf[off : off + 1] = struct.pack("<b", disp)
        return bytes(self.buf)


def generate_pedal_lut(mode: str) -> bytes:
    """Return 64-byte foot-pedal / slider ADC speed-tier LUT for 0xFFE38E3C..0xFFE38E7B."""
    if mode == "stock":
        return STOCK_PEDAL_LUT
    if mode != "soft":
        raise ValueError(f"Unsupported pedal-lut mode: {mode!r}")
    lut = [max(2, min(40, round(2 + 38 * ((min(i, 60) / 60.0) ** PEDAL_LUT_POWER)))) for i in range(64)]
    assert len(lut) == 64
    assert lut[0] == 2 and lut[-1] == 40
    assert all(lut[i] <= lut[i + 1] for i in range(63)), "Pedal LUT must be monotonically non-decreasing"
    assert min(lut) >= 2, "Floor must stay >= Tier 2 to prevent false 0x19 low-speed stall"
    return bytes(lut)


def build_overlay(
    rewind_default: int,
    tiein_stitches: int,
    tiein_tier: int,
    enable_corner_pause: bool = True,
    enable_diag_overlay: bool = True,
    enable_diag_fault_hook: bool = True,
    enable_fast_reverse: bool = False,
    enable_usb_sew_patterns: bool = True,
) -> tuple[bytes, dict[int, int], dict[str, int], dict[str, int]]:
    """
    Assemble unified Plan A (Re-Home + Auto-Rewind + Micro-Nudge + Unhomed Gates),
    optional Plan B (Tie-In Speed Cap), optional Candidate 7 (Corner-Pause),
    optional Candidate 5 (3-page Diagnostic LCD Overlay & Dual-Slot Fault Capture),
    optional Candidate 8 (Isolated K41 Fast Reverse), and optional USB Sewing Patterns
    sequentially in a single pass at 0xFFF90000+.
    """
    a = RxAsm(ADDR_OVERLAY_BASE)

    def draw_text(lbl: str, y: int, x: int):
        a.mov_label32(lbl, 1)    # R1 = str
        a.mov_imm4(1, 2)         # R2 = color (1 = black)
        a.mov_uimm8(y, 3)        # R3 = y
        a.mov_uimm8(x, 4)        # R4 = x
        a.bsr_abs(ADDR_LCD_TEXT)

    def emit_lit_str(text: str):
        for ch in text:
            a.mov_b_imm_ind(ord(ch), 14)
            a.add_imm4(1, 14)

    def emit_buf_draw(y: int, x: int = 4):
        a.mov_b_imm_ind(0, 14)
        a.mov_reg(0, 1)
        a.mov_imm4(1, 2)
        a.mov_uimm8(y, 3)
        a.mov_uimm8(x, 4)
        a.bsr_abs(ADDR_LCD_TEXT)

    def set_homing_err_bit(bit: int):
        a.mov_imm32(ADDR_HOMING_ST_0, 14)
        a.bclr_ind(bit, 14)
        a.mov_imm32(ADDR_HOMING_ST_2, 14)
        a.bset_ind(bit, 14)
        a.mov_imm32(ADDR_HOMING_ST_1, 14)
        a.bclr_ind(bit, 14)

    # =========================================================
    # Entry: custom_rehome_and_resume() @ 0xFFF90000
    # =========================================================
    a.label("custom_rehome_and_resume")
    a.pushm(6, 13)               # Protect all callee-saved R6..R13 across deep stock calls

    # 1. Safety guard: if currently stitching (DAT_00011dbc & 0x40), error-beep and return
    a.mov_imm32(ADDR_EMB_STITCH_BUSY, 1)
    a.movu_b_ind(1, 1)
    a.and_simm8(0x40, 1)
    a.cmp_uimm8(0, 1)
    a.beq_w("not_stitching")
    a.bsr_abs(ADDR_BEEP_ERROR)
    a.bra_w("done")

    a.label("not_stitching")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)

    # 2. Draw Confirmation / Remove Hoop prompt
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_LCD_CLEAR)
    draw_text("s_title", 2,  4)
    draw_text("s_l1",    15, 4)
    draw_text("s_l2",    26, 4)
    draw_text("s_l3",    38, 4)
    draw_text("s_l4",    52, 4)
    a.bsr_lbl("flush_lcd")

    # 3. Wait for key press: OK (0x20) confirms, anything else cancels cleanly
    a.label("wait_confirm")
    a.bsr_abs(ADDR_POLL_KEY)
    a.cmp_uimm8(0, 1)
    a.beq_w("wait_confirm")
    a.cmp_uimm8(KEY_OK, 1)
    a.beq_w("do_home")

    # Cancelled cleanly: click + redraw Main Embroidery screen
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bsr_abs(ADDR_EMB_DRAW_MAIN)
    a.bra_w("done")

    # 4. Confirmed! Show 'HOMING CARRIAGE...' screen
    a.label("do_home")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bsr_lbl("draw_homing_msg")

    # 5. Clear homing status bytes (0x12B66..0x12B68) + lock out motion until homing & re-attach succeed
    a.bsr_lbl("apply_lockout")
    a.mov_imm4(0, 2)
    a.mov_imm32(ADDR_HOMING_ST_0, 1)
    a.mov_b_to_ind(2, 1)
    a.mov_imm32(ADDR_HOMING_ST_1, 1)
    a.mov_b_to_ind(2, 1)
    a.mov_imm32(ADDR_HOMING_ST_2, 1)
    a.mov_b_to_ind(2, 1)

    # 5a. Optical X/Y homing
    a.bsr_abs(ADDR_EMB_HOME_XY)
    a.cmp_uimm8(0, 1)
    a.bne_w("xy_home_ok")

    # Failure Path A: non-resetting error exit + lockout
    set_homing_err_bit(0)
    a.mov_label32("s_err_xy", 1)
    a.bra_w("homing_fatal_abort")

    # 5b. Hoop bounds homing & X zero (DAT_00012ada = 0)
    a.label("xy_home_ok")
    a.bsr_abs(ADDR_EMB_HOME_OFFSET)
    a.cmp_uimm8(0, 1)
    a.bne_w("frame_home_loop")

    # Failure Path B: non-resetting error exit + lockout
    set_homing_err_bit(1)
    a.mov_label32("s_err_bnd", 1)

    a.label("homing_fatal_abort")
    a.mov_reg(1, 6)              # Preserve error title pointer in callee-saved R6 across helper calls
    a.bsr_abs(ADDR_EMB_HOME_CLEAN)
    a.bsr_lbl("apply_lockout")
    a.bsr_abs(ADDR_BEEP_ERROR)
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_LCD_CLEAR)
    a.mov_reg(6, 1)
    a.mov_imm4(1, 2)
    a.mov_uimm8(6, 3)
    a.mov_uimm8(4, 4)
    a.bsr_abs(ADDR_LCD_TEXT)
    draw_text("s_err_1", 20, 4)
    draw_text("s_err_2", 34, 4)
    draw_text("s_err_3", 50, 4)
    a.bsr_lbl("flush_lcd")

    a.label("wait_err_ok")
    a.bsr_abs(ADDR_POLL_KEY)
    a.cmp_uimm8(KEY_OK, 1)
    a.bne_w("wait_err_ok")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bsr_abs(ADDR_EMB_DRAW_MAIN)
    a.bra_w("done")

    # 5c. Optical Y-center slot scan (zeroes Y: DAT_00012adc = 0) with 2-choice Retry/Abort
    a.label("frame_home_loop")
    a.bsr_abs(ADDR_EMB_HOME_FRAME)
    a.cmp_uimm8(0, 1)
    a.bne_w("frame_home_ok")

    set_homing_err_bit(2)
    a.bsr_abs(ADDR_BEEP_ERROR)
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_LCD_CLEAR)
    draw_text("s_err_frm", 6,  4)
    draw_text("s_frm_1",   20, 4)
    draw_text("s_frm_2",   36, 4)
    draw_text("s_frm_3",   50, 4)
    a.bsr_lbl("flush_lcd")

    a.label("wait_frame_err")
    a.bsr_abs(ADDR_POLL_KEY)
    a.cmp_uimm8(0, 1)
    a.beq_w("wait_frame_err")
    a.cmp_uimm8(KEY_OK, 1)
    a.bne_w("frame_err_abort")

    # Retry pressed (OK = 0x20)
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bsr_lbl("draw_homing_msg")
    a.bra_w("frame_home_loop")

    # Abort pressed (any other key, e.g. SET)
    a.label("frame_err_abort")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bsr_abs(ADDR_EMB_HOME_CLEAN)
    a.bsr_lbl("apply_lockout")
    a.bsr_abs(ADDR_EMB_DRAW_MAIN)
    a.bra_w("done")

    # =========================================================
    # 6. Homed cleanly at (0, 0)! Check (DAT_000101f0 & 1) before rewind / micro-nudge
    # =========================================================
    a.label("frame_home_ok")
    a.mov_imm32(ADDR_EMB_FLAGS_1, 14)
    a.movu_b_ind(14, 1)
    a.and_simm8(1, 1)
    a.cmp_uimm8(0, 1)
    a.bne_w("design_reattach")

    # 6a. No design loaded: skip rewind and micro-nudge cleanly
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_LCD_CLEAR)
    draw_text("s_done1",   6,  4)
    draw_text("s_done2",   20, 4)
    draw_text("s_nodsgn1", 36, 4)
    draw_text("s_nodsgn2", 50, 4)
    a.bsr_lbl("flush_lcd")

    a.label("wait_nodsgn_ok")
    a.bsr_abs(ADDR_POLL_KEY)
    a.cmp_uimm8(KEY_OK, 1)
    a.bne_w("wait_nodsgn_ok")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)

    # Restore valid hoop bit if detected (do NOT enable Start/Stop gate with no design loaded)
    a.mov_imm32(ADDR_HOOP_FLAGS, 14)
    a.movu_b_ind(14, 1)
    a.and_simm8(1, 1)
    a.cmp_uimm8(0, 1)
    a.beq_w("nodsgn_clear_moves")
    a.bset_ind(1, 14)
    a.label("nodsgn_clear_moves")
    a.bsr_lbl("clear_move_flags")
    a.bsr_abs(ADDR_EMB_DRAW_MAIN)
    a.bra_w("done")

    # 6b. Design loaded: prompt re-attach + adjustable auto-rewind count (R7 = 0..10)
    a.label("design_reattach")
    a.mov_uimm8(rewind_default, 7)

    a.label("draw_reattach")
    a.mov_imm32(ADDR_POPUP_ACTIVE, 14)
    a.mov_imm4(0, 1)
    a.mov_b_to_ind(1, 14)        # Clear non-blocking popup flag (0x20B9) before redraw
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_LCD_CLEAR)
    draw_text("s_done1",   4,  4)
    draw_text("s_done2",   18, 4)
    a.bsr_lbl("draw_rewind_line")
    draw_text("s_done_rw", 50, 4)
    a.bsr_lbl("flush_lcd")

    a.label("wait_reattach")
    a.bsr_abs(ADDR_POLL_KEY)
    a.cmp_uimm8(KEY_OK, 1)
    a.beq_w("reattach_confirmed")
    a.cmp_uimm8(KEY_STITCH_MINUS, 1)
    a.beq_w("dec_rewind")
    a.cmp_uimm8(KEY_STITCH_PLUS, 1)
    a.beq_w("inc_rewind")
    a.bra_w("wait_reattach")

    a.label("dec_rewind")
    a.cmp_uimm8(0, 7)
    a.beq_w("rw_beep_err")
    a.sub_imm4(1, 7)
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bra_w("draw_reattach")

    a.label("inc_rewind")
    a.cmp_uimm8(10, 7)
    a.bge_w("rw_beep_err")
    a.add_imm4(1, 7)
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bra_w("draw_reattach")

    a.label("rw_beep_err")
    a.bsr_abs(ADDR_BEEP_ERROR)
    a.bra_w("wait_reattach")

    # 7. Item 3 + Adj #1: Needle-down gate BEFORE unlocking/moving, and check emb_ui_ffeb2b1e return
    a.label("reattach_confirmed")
    a.mov_imm32(ADDR_PORTD_PIDR, 14)
    a.btst_ind(6, 14)            # PORTD.6 == 1 -> Needle safely UP (TDC)
    a.bne_b("reattach_needle_ok")
    a.bsr_abs(ADDR_BEEP_ERROR)
    a.bra_w("wait_reattach")

    a.label("reattach_needle_ok")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    # Restore valid-hoop temporarily for emb_ui_ffeb2b1e(0), keeping Start/Stop (0x12B5C bit 2) LOCKED
    a.mov_imm32(ADDR_HOOP_FLAGS, 14)
    a.movu_b_ind(14, 1)
    a.and_simm8(1, 1)
    a.cmp_uimm8(0, 1)
    a.beq_w("skip_hoop_restore")
    a.bset_ind(1, 14)            # Restore DAT_00013010 |= 2 (hoop valid for emb_ui_ffeb2b1e)
    a.label("skip_hoop_restore")
    a.bsr_lbl("clear_move_flags")

    # Return carriage smoothly to exact paused stitch coordinate; check defined 0/1 return in R1
    a.mov_imm4(0, 1)             # param_1 = 0 (silent)
    a.bsr_abs(ADDR_EMB_CUR_POS)  # emb_ui_ffeb2b1e(0) -> 1=moved OK, 0=declined/failed
    a.movu_b_reg(1, 1)
    a.cmp_uimm8(0, 1)
    a.bne_w("reattach_moved_ok")

    # If emb_ui_ffeb2b1e(0) returned 0, re-lock motion flags, clear 0x20B9 popup flag, and redraw wait_reattach
    a.bsr_lbl("apply_lockout")
    a.bsr_abs(ADDR_BEEP_ERROR)
    a.bra_w("draw_reattach")

    a.label("reattach_moved_ok")
    a.mov_imm32(ADDR_MOTOR_GATE, 14)
    a.bset_ind(2, 14)            # Safe now: enable DAT_00012b5c |= 4 (Start/Stop & pedal)

    # 8. Bounded Auto-Rewind Loop (stops on block start 0x11DA0==0, stitch 0x11DC2<=1, or USB error 0x101F1&0x20)
    a.label("rewind_loop")
    a.cmp_uimm8(0, 7)
    a.beq_w("enter_nudge")
    a.mov_imm32(ADDR_EMB_FLAGS_2, 14)
    a.btst_ind(5, 14)            # DAT_000101f1 & 0x20 == 1 -> USB/FatFs read/seek error
    a.bne_w("enter_nudge")
    a.mov_imm32(ADDR_BLK_STITCH_IDX, 14)
    a.movu_w_ind(14, 1)
    a.cmp_uimm8(0, 1)
    a.beq_w("enter_nudge")
    a.mov_imm32(ADDR_DISP_STITCH_NUM, 14)
    a.movu_w_ind(14, 1)
    a.cmp_uimm8(1, 1)
    a.ble_w("enter_nudge")
    a.mov_imm4(0, 1)             # silent 1-stitch rewind (works for built-in & USB VP3)
    a.bsr_abs(ADDR_EMB_REWIND_1)
    a.sub_imm4(1, 7)
    a.bra_w("rewind_loop")

    # 9. 0.1 mm Micro-Nudge Jog Screen (R8 = accX, R9 = accY matching stock DAT_0001300c/e sign)
    #    Stock polarity: Left (K28) -> dx=+1, Right (K30) -> dx=-1, Up (K31) -> dy=+1, Down (K29) -> dy=-1
    a.label("enter_nudge")
    a.mov_imm4(0, 8)
    a.mov_imm4(0, 9)

    a.label("draw_nudge")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_LCD_CLEAR)
    draw_text("s_nud_hdr", 4, 4)
    a.bsr_lbl("draw_nudge_xy")
    draw_text("s_nud_1", 36, 4)
    draw_text("s_nud_2", 50, 4)
    a.bsr_lbl("flush_lcd")

    a.label("wait_nudge")
    a.bsr_abs(ADDR_POLL_KEY)
    a.cmp_uimm8(KEY_OK, 1)
    a.beq_w("nudge_ok")
    a.cmp_uimm8(KEY_SET, 1)
    a.beq_w("nudge_undo")
    a.cmp_uimm8(KEY_LEFT, 1)
    a.beq_w("nud_left")
    a.cmp_uimm8(KEY_RIGHT, 1)
    a.beq_w("nud_right")
    a.cmp_uimm8(KEY_UP, 1)
    a.beq_w("nud_up")
    a.cmp_uimm8(KEY_DOWN, 1)
    a.beq_w("nud_down")
    a.bra_w("wait_nudge")

    a.label("nud_left")
    a.mov_imm4(1, 10)
    a.mov_imm4(0, 11)
    a.bra_w("try_nudge_step")

    a.label("nud_right")
    a.mov_imm32(-1, 10)
    a.mov_imm4(0, 11)
    a.bra_w("try_nudge_step")

    a.label("nud_up")
    a.mov_imm4(0, 10)
    a.mov_imm4(1, 11)
    a.bra_w("try_nudge_step")

    a.label("nud_down")
    a.mov_imm4(0, 10)
    a.mov_imm32(-1, 11)

    # Gate D-pad step on: Needle TDC UP -> Soft +-5.0 mm clamp -> Phys hoop bounds -> Live emb_ui_ffeab925
    a.label("try_nudge_step")
    a.mov_imm32(ADDR_PORTD_PIDR, 14)
    a.btst_ind(6, 14)            # PORTD.6 == 1 -> Needle safely UP
    a.beq_w("nudge_reject")

    a.mov_reg(8, 1)
    a.add_reg(10, 1)
    a.cmp_simm8(-NUDGE_SOFT_LIMIT, 1)
    a.blt_w("nudge_reject")
    a.cmp_simm8(NUDGE_SOFT_LIMIT, 1)
    a.bgt_w("nudge_reject")

    a.mov_reg(9, 1)
    a.add_reg(11, 1)
    a.cmp_simm8(-NUDGE_SOFT_LIMIT, 1)
    a.blt_w("nudge_reject")
    a.cmp_simm8(NUDGE_SOFT_LIMIT, 1)
    a.bgt_w("nudge_reject")

    # Physical X carriage bounds: -2 - max_raw <= DAT_00012ada + dx <= 2 - min_raw
    a.mov_imm32(ADDR_CARRIAGE_X, 14)
    a.mov_w_ind(14, 3)
    a.add_reg(10, 3)
    a.mov_imm32(ADDR_HOOP_X_MAX_RAW, 14)
    a.mov_w_ind(14, 2)
    a.mov_imm32(-2, 1)
    a.sub_reg(2, 1)
    a.cmp_reg(1, 3)
    a.blt_w("nudge_reject")
    a.mov_imm32(ADDR_HOOP_X_MIN_RAW, 14)
    a.mov_w_ind(14, 2)
    a.mov_imm4(2, 1)
    a.sub_reg(2, 1)
    a.cmp_reg(1, 3)
    a.bgt_w("nudge_reject")

    # Physical Y carriage bounds: -2 - max_raw <= DAT_00012adc + dy <= 2 - min_raw
    a.mov_imm32(ADDR_CARRIAGE_Y, 14)
    a.mov_w_ind(14, 3)
    a.add_reg(11, 3)
    a.mov_imm32(ADDR_HOOP_Y_MAX_RAW, 14)
    a.mov_w_ind(14, 2)
    a.mov_imm32(-2, 1)
    a.sub_reg(2, 1)
    a.cmp_reg(1, 3)
    a.blt_w("nudge_reject")
    a.mov_imm32(ADDR_HOOP_Y_MIN_RAW, 14)
    a.mov_w_ind(14, 2)
    a.mov_imm4(2, 1)
    a.sub_reg(2, 1)
    a.cmp_reg(1, 3)
    a.bgt_w("nudge_reject")

    # Speculatively apply offsets and validate live design-in-hoop via stock emb_ui_ffeab925
    a.mov_imm32(ADDR_DESIGN_OFF_X, 14)
    a.mov_w_ind(14, 15)
    a.add_reg(10, 15)
    a.mov_w_to_ind(15, 14)
    a.mov_imm32(ADDR_DESIGN_OFF_Y, 14)
    a.mov_w_ind(14, 15)
    a.add_reg(11, 15)
    a.mov_w_to_ind(15, 14)

    a.mov_imm4(0, 1)             # X-axis bounds check
    a.bsr_abs(ADDR_EMB_BOUNDS_CHK)
    a.movu_b_reg(1, 1)
    a.cmp_uimm8(0, 1)
    a.beq_w("nudge_revert_reject")

    a.mov_imm4(1, 1)             # Y-axis bounds check
    a.bsr_abs(ADDR_EMB_BOUNDS_CHK)
    a.movu_b_reg(1, 1)
    a.cmp_uimm8(0, 1)
    a.beq_w("nudge_revert_reject")

    # Bounds passed! Execute synchronous 0.1 mm carriage step before committing accX/accY
    a.bsr_lbl("sync_emb_move")
    a.cmp_uimm8(0, 1)
    a.beq_w("nudge_revert_fault")
    a.add_reg(10, 8)
    a.add_reg(11, 9)
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bra_w("draw_nudge")

    a.label("nudge_revert_fault")
    a.mov_imm32(ADDR_DESIGN_OFF_X, 14)
    a.mov_w_ind(14, 15)
    a.sub_reg(10, 15)
    a.mov_w_to_ind(15, 14)
    a.mov_imm32(ADDR_DESIGN_OFF_Y, 14)
    a.mov_w_ind(14, 15)
    a.sub_reg(11, 15)
    a.mov_w_to_ind(15, 14)

    a.label("nudge_hw_fault")
    set_homing_err_bit(0)
    a.mov_label32("s_err_xy", 1)
    a.bra_w("homing_fatal_abort")

    a.label("nudge_revert_reject")
    a.mov_imm32(ADDR_DESIGN_OFF_X, 14)
    a.mov_w_ind(14, 15)
    a.sub_reg(10, 15)
    a.mov_w_to_ind(15, 14)
    a.mov_imm32(ADDR_DESIGN_OFF_Y, 14)
    a.mov_w_ind(14, 15)
    a.sub_reg(11, 15)
    a.mov_w_to_ind(15, 14)

    a.label("nudge_reject")
    a.bsr_abs(ADDR_BEEP_ERROR)
    a.bra_w("wait_nudge")

    # SET pressed inside Micro-Nudge: undo accX/accY (keep rewind!)
    a.label("nudge_undo")
    a.cmp_uimm8(0, 8)
    a.bne_w("nudge_undo_move")
    a.cmp_uimm8(0, 9)
    a.beq_w("nudge_ok")

    a.label("nudge_undo_move")
    a.mov_imm32(ADDR_PORTD_PIDR, 14)
    a.btst_ind(6, 14)            # Needle must be UP before reverting physical carriage offset
    a.beq_w("nudge_reject")
    a.mov_imm32(ADDR_DESIGN_OFF_X, 14)
    a.mov_w_ind(14, 15)
    a.sub_reg(8, 15)
    a.mov_w_to_ind(15, 14)
    a.mov_imm32(ADDR_DESIGN_OFF_Y, 14)
    a.mov_w_ind(14, 15)
    a.sub_reg(9, 15)
    a.mov_w_to_ind(15, 14)
    a.neg_reg(8, 10)
    a.neg_reg(9, 11)
    a.bsr_lbl("sync_emb_move")
    a.cmp_uimm8(0, 1)
    a.beq_w("nudge_hw_fault")

    # Commit / Exit back to Main Embroidery screen (scr=0x1c) & arm Plan B via emb_vp3_ffe9bb48
    a.label("nudge_ok")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.bsr_abs(ADDR_EMB_SPEED_RESET)
    a.bsr_abs(ADDR_EMB_DRAW_MAIN)

    a.label("done")
    a.popm(6, 13)
    a.rts()

    # =========================================================
    # Helper: sync_emb_move(dx in R10, dy in R11) -> emb_ui_ffeb0016 + bounded busy wait
    #   Returns R1=1 on completion, or R1=0 after de-energizing steppers on timeout.
    #   Note: During Micro-Nudge (0x11DBC & 0x40 == 0), 0x11DBC & 0x20 is always 0.
    # =========================================================
    a.label("sync_emb_move")
    a.mov_reg(10, 1)
    a.mov_reg(11, 2)
    a.mov_imm4(4, 3)
    a.bsr_abs(ADDR_EMB_MOVE)
    a.mov_imm32(SYNC_WAIT_MAX_ITERS, 15)
    a.label("wait_step_xy")
    a.mov_imm32(ADDR_X_STEP_BUSY, 14)
    a.btst_ind(0, 14)
    a.bne_b("wait_step_tick")
    a.mov_imm32(ADDR_Y_STEP_BUSY, 14)
    a.btst_ind(0, 14)
    a.beq_b("sync_move_ok")
    a.label("wait_step_tick")
    a.sub_imm4(1, 15)
    a.cmp_uimm8(0, 15)
    a.bne_b("wait_step_xy")
    # Hardware/timer stall timeout: stop timers & de-energize coils, clear busy flags, return 0
    a.bsr_abs(ADDR_EMB_HOME_CLEAN)
    a.mov_imm32(ADDR_X_STEP_BUSY, 14)
    a.bclr_ind(0, 14)
    a.mov_imm32(ADDR_Y_STEP_BUSY, 14)
    a.bclr_ind(0, 14)
    a.mov_imm4(0, 1)
    a.rts()
    a.label("sync_move_ok")
    a.mov_imm4(1, 1)
    a.rts()

    # =========================================================
    # Helper: draw_rewind_line() -> renders "Rewind: NN st (-/+)" from R7 (0..10)
    # =========================================================
    a.label("draw_rewind_line")
    a.add_simm8_sp(-24)
    a.mov_reg(0, 14)             # R14 = dst buffer on stack
    for ch in "Rewind: ":
        a.mov_b_imm_ind(ord(ch), 14)
        a.add_imm4(1, 14)
    a.cmp_uimm8(10, 7)
    a.beq_b("rw_ten")
    a.mov_b_imm_ind(ord("0"), 14)
    a.add_imm4(1, 14)
    a.mov_reg(7, 1)
    a.mov_uimm8(ord("0"), 2)
    a.add_reg(2, 1)
    a.mov_b_to_ind(1, 14)
    a.add_imm4(1, 14)
    a.bra_w("rw_suffix")
    a.label("rw_ten")
    a.mov_b_imm_ind(ord("1"), 14)
    a.add_imm4(1, 14)
    a.mov_b_imm_ind(ord("0"), 14)
    a.add_imm4(1, 14)
    a.label("rw_suffix")
    for ch in " st (-/+)":
        a.mov_b_imm_ind(ord(ch), 14)
        a.add_imm4(1, 14)
    a.mov_b_imm_ind(0, 14)
    a.mov_reg(0, 1)
    a.mov_imm4(1, 2)
    a.mov_uimm8(34, 3)
    a.mov_imm4(4, 4)
    a.bsr_abs(ADDR_LCD_TEXT)
    a.add_simm8_sp(24)
    a.rts()

    # =========================================================
    # Helper: draw_nudge_xy() -> renders "X 0.0   Y 0.0" or "X R0.3  Y U0.2" from R8/R9
    # =========================================================
    a.label("draw_nudge_xy")
    a.add_simm8_sp(-24)
    a.mov_reg(0, 14)             # R14 = dst buffer on stack
    a.mov_reg(8, 1)
    a.mov_uimm8(ord("X"), 2)
    a.mov_uimm8(ord("L"), 3)
    a.mov_uimm8(ord("R"), 4)
    a.bsr_lbl("format_axis_field")
    a.mov_b_imm_ind(ord(" "), 14)
    a.add_imm4(1, 14)
    a.mov_b_imm_ind(ord(" "), 14)
    a.add_imm4(1, 14)
    a.mov_reg(9, 1)
    a.mov_uimm8(ord("Y"), 2)
    a.mov_uimm8(ord("U"), 3)
    a.mov_uimm8(ord("D"), 4)
    a.bsr_lbl("format_axis_field")
    a.mov_b_imm_ind(0, 14)
    a.mov_reg(0, 1)
    a.mov_imm4(1, 2)
    a.mov_uimm8(20, 3)
    a.mov_imm4(4, 4)
    a.bsr_abs(ADDR_LCD_TEXT)
    a.add_simm8_sp(24)
    a.rts()

    # Formats "A 0.0 " (when val==0) or "A D#.#" (when val!=0); preserves R6..R13
    a.label("format_axis_field")
    a.mov_b_to_ind(2, 14)        # 'X' or 'Y'
    a.add_imm4(1, 14)
    a.mov_b_imm_ind(ord(" "), 14)
    a.add_imm4(1, 14)
    a.cmp_uimm8(0, 1)
    a.bne_b("f_nonzero")
    for ch in "0.0 ":
        a.mov_b_imm_ind(ord(ch), 14)
        a.add_imm4(1, 14)
    a.rts()
    a.label("f_nonzero")
    a.cmp_uimm8(0, 1)
    a.blt_b("f_neg")
    a.mov_b_to_ind(3, 14)        # positive dir char ('L' or 'U')
    a.add_imm4(1, 14)
    a.bra_w("f_digits")
    a.label("f_neg")
    a.neg_reg(1, 1)
    a.mov_b_to_ind(4, 14)        # negative dir char ('R' or 'D')
    a.add_imm4(1, 14)
    a.label("f_digits")
    a.mov_imm4(0, 5)             # R5 = whole mm (0..5)
    a.label("f_div10")
    a.cmp_uimm8(10, 1)
    a.blt_b("f_emit_num")
    a.sub_imm4(10, 1)
    a.add_imm4(1, 5)
    a.bra_w("f_div10")
    a.label("f_emit_num")
    a.mov_uimm8(ord("0"), 2)
    a.add_reg(2, 5)
    a.mov_b_to_ind(5, 14)
    a.add_imm4(1, 14)
    a.mov_b_imm_ind(ord("."), 14)
    a.add_imm4(1, 14)
    a.add_reg(2, 1)
    a.mov_b_to_ind(1, 14)
    a.add_imm4(1, 14)
    a.rts()

    # =========================================================
    # Helper: clear_move_flags() -> clears Park/Cut/Center & abort fallback flags
    # =========================================================
    a.label("clear_move_flags")
    a.mov_imm32(ADDR_MOVE_FLAGS_0, 1)
    a.movu_b_ind(1, 2)
    a.and_simm8(0xF8, 2)
    a.mov_b_to_ind(2, 1)
    a.mov_imm32(ADDR_MOVE_FLAGS_1, 14)
    a.bclr_ind(1, 14)
    a.rts()

    # =========================================================
    # Helper: draw_homing_msg()
    # =========================================================
    a.label("draw_homing_msg")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_LCD_CLEAR)
    draw_text("s_home1", 20, 8)
    draw_text("s_home2", 36, 20)
    a.bra_w("flush_lcd")         # tail-call returns via flush_lcd's RTS

    # =========================================================
    # Helper: apply_lockout() -> disables Start/Stop & unhomed carriage moves
    # =========================================================
    a.label("apply_lockout")
    a.mov_imm32(ADDR_MOTOR_GATE, 14)
    a.bclr_ind(2, 14)            # DAT_00012b5c &= 0xFB (blocks Start/Stop & foot pedal)
    a.mov_imm32(ADDR_HOOP_FLAGS, 14)
    a.bclr_ind(1, 14)            # DAT_00013010 &= 0xFD (blocks Cut/Center/Origin/Trace/Step)
    a.mov_imm32(ADDR_MOVE_FLAGS_1, 14)
    a.bset_ind(1, 14)            # DAT_00013009 |= 0x02 (blocks Current Pos fallback)
    a.rts()

    # =========================================================
    # Helper: flush_lcd() -> lcd_flush_framebuffer(0, 0, 64, 128, [SP]=0x20CB)
    # =========================================================
    a.label("flush_lcd")
    a.sub_sp(4)
    a.mov_imm32(ADDR_LCD_FB, 14)
    a.mov_l_to_ind(14, 0)        # [R0] = 0x000020CB
    a.mov_uimm8(0x80, 4)         # R4 = 128
    a.mov_uimm8(0x40, 3)         # R3 = 64
    a.mov_imm4(0, 1)             # R1 = 0
    a.mov_reg(1, 2)              # R2 = 0
    a.bsr_abs(ADDR_LCD_FLUSH)
    a.add_sp(4)
    a.rts()

    if enable_diag_overlay or enable_usb_sew_patterns:
        # Redraw Sewing Settings (mode 4) via exact read-only sequence from 0xFFE95146..0xFFE95189
        a.label("redraw_sew_settings")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_LCD_CLEAR)
        a.mov_uimm8(10, 3)
        a.mov_imm4(2, 2)
        a.mov_imm4(1, 1)
        a.mov_reg(1, 4)
        a.bsr_abs(ADDR_SEW_SET_HDR1)
        a.sub_sp(4)
        a.mov_b_imm_ind(1, 0)
        a.mov_uimm8(0x80, 4)
        a.mov_uimm8(0x0B, 3)
        a.mov_imm4(0, 1)
        a.mov_reg(1, 2)
        a.bsr_abs(ADDR_SEW_SET_HDR2)
        a.add_sp(4)
        a.bsr_abs(ADDR_SEW_SET_LIST)
        a.bra_w("flush_lcd")

    # =========================================================
    # Unhomed-Motion Key-Table Gate Trampolines (0 stack overhead)
    # Blocks Stitch +/-, Color +/-, Trace CW/CCW, Baste, D-pad
    # whenever any homing fault bit is latched in DAT_00012b68 & 7.
    # =========================================================
    unique_targets: dict[int, str] = {}
    for _, suffix, stock_handler, _ in UNHOMED_KEY_HOOKS:
        if stock_handler not in unique_targets:
            lbl = f"gate_{suffix}"
            unique_targets[stock_handler] = lbl
            a.label(lbl)
            a.mov_imm32(stock_handler, 1)
            a.bra_w("unhomed_gate_common")

    a.label("unhomed_gate_common")
    a.mov_imm32(ADDR_HOMING_ST_2, 14)
    a.movu_b_ind(14, 14)
    a.and_simm8(0x07, 14)
    a.cmp_uimm8(0, 14)
    a.bne_w("unhomed_gate_beep")
    a.jmp_reg(1)
    a.label("unhomed_gate_beep")
    a.bra_abs(ADDR_BEEP_ERROR)

    # Safe K19 (Set) gate: during homing lockout, open scr=0x01 without calling emb_ui_ffeb3907()
    a.label("k19_set_safe_gate")
    a.mov_imm32(ADDR_HOMING_ST_2, 14)
    a.movu_b_ind(14, 14)
    a.and_simm8(0x07, 14)
    a.cmp_uimm8(0, 14)
    a.bne_w("k19_locked_open")
    a.bra_abs(ADDR_STOCK_K19_SET)

    a.label("k19_locked_open")
    a.bsr_abs(ADDR_CHECK_MODE_READY)
    a.cmp_uimm8(1, 1)
    a.bne_w("unhomed_gate_beep")
    a.mov_imm4(1, 1)
    a.bsr_abs(ADDR_BEEP_CLICK)
    a.mov_imm32(ADDR_SCR_ID, 14)
    a.movu_b_ind(14, 14)
    a.mov_imm32(ADDR_SAVED_SCR_ID, 15)
    a.mov_b_to_ind(14, 15)
    a.bra_abs(ADDR_EMB_DRAW_SET)

    # =========================================================
    # Plan B: Cold-Boot Safe Automatic Tie-In Speed Cap (0x0001E800 32-bit magic state)
    # =========================================================
    if tiein_stitches > 0:
        assert 5 <= tiein_stitches <= 10

        # R14-only arming hook for 0xFFE9BB48; leaves R15 and [SP] untouched.
        # Ignores stitch-10 uninterrupted continuation call (0xFFE9BDA9 -> ret PC 0xFFE9BDAC).
        a.label("tiein_arm_hook")
        a.mov_l_ind_sp(14)
        a.cmp_imm32(ADDR_STITCH10_RETPC, 14)
        a.beq_b("tiein_arm_skip")
        a.mov_imm32(ADDR_TIEIN_STATE, 14)
        a.mov_l_imm32_ind(TIEIN_MAGIC_ARMED, 14)
        a.label("tiein_arm_skip")
        a.mov_imm32(ADDR_SPEED_WIN_CNT, 14)  # displaced instruction from 0xFFE9BB48
        a.bra_abs(ADDR_HOOK_BB48_RET)

        # Speed clamp hook for 0xFFE9BC25 (BSR.A emb_ui_ffea84fa):
        # Reads 32-bit [0x0001E800]: only TIEIN_MAGIC_ARMED (0x54494501) or TIEIN_MAGIC_ACTIVE
        # (0x54494502) engage clamping; any power-on SRAM garbage clears [0x0001E800] to 0
        # and passes through unclamped.
        a.label("tiein_clamp_hook")
        a.mov_imm32(ADDR_TIEIN_STATE, 14)
        a.mov_l_ind(14, 15)
        a.cmp_imm32(TIEIN_MAGIC_ARMED, 15)
        a.beq_b("tiein_start_window")
        a.cmp_imm32(TIEIN_MAGIC_ACTIVE, 15)
        a.bne_b("tiein_clear_and_pass")
        a.mov_imm32(ADDR_SPEED_WIN_CNT, 15)
        a.movu_b_ind(15, 15)
        a.cmp_uimm8(0, 15)
        a.bne_b("tiein_do_clamp")

        a.label("tiein_clear_and_pass")
        a.mov_l_imm32_ind(TIEIN_IDLE, 14)
        a.bra_abs(ADDR_EMB_SPEED_SET)

        a.label("tiein_start_window")
        a.mov_l_imm32_ind(TIEIN_MAGIC_ACTIVE, 14)
        a.mov_imm32(ADDR_SPEED_WIN_CNT, 14)
        a.mov_b_imm_ind(10 - tiein_stitches, 14)

        a.label("tiein_do_clamp")
        a.movu_b_reg(1, 1)
        a.cmp_uimm8(tiein_tier, 1)
        a.bleu_b("tiein_pass")       # never raise a slower long-stitch tier (e.g. 4/5)
        a.mov_uimm8(tiein_tier, 1)

        a.label("tiein_pass")
        a.bra_abs(ADDR_EMB_SPEED_SET)

    # =========================================================
    # Candidate 7: Discrete Corner-Pause Positioning (scr=0x01 K23 'Mem ->')
    # =========================================================
    cp_entry_addr = 0
    if enable_corner_pause:
        cp_entry_addr = a.pc()
        a.label("corner_pause_entry")
        a.pushm(6, 13)

        # All 5 safety gates checked BEFORE modifying DAT_0001300b:
        # 1. Homed cleanly (DAT_00012b68 & 7 == 0)
        a.mov_imm32(ADDR_HOMING_ST_2, 14)
        a.movu_b_ind(14, 1)
        a.and_simm8(0x07, 1)
        a.cmp_uimm8(0, 1)
        a.bne_w("cp_entry_reject")
        # 2. Valid hoop ready (DAT_00013010 & 2 != 0)
        a.mov_imm32(ADDR_HOOP_FLAGS, 14)
        a.btst_ind(1, 14)
        a.beq_w("cp_entry_reject")
        # 3. Design loaded (DAT_000101f0 & 1 != 0)
        a.mov_imm32(ADDR_EMB_FLAGS_1, 14)
        a.btst_ind(0, 14)
        a.beq_w("cp_entry_reject")
        # 4. Motor idle (DAT_00011dbc & 0x40 == 0)
        a.mov_imm32(ADDR_EMB_STITCH_BUSY, 14)
        a.btst_ind(6, 14)
        a.bne_w("cp_entry_reject")
        # 5. Needle TDC UP (PORTD.6 == 1)
        a.mov_imm32(ADDR_PORTD_PIDR, 14)
        a.btst_ind(6, 14)
        a.bne_b("cp_entry_ok")

        a.label("cp_entry_reject")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.bra_w("cp_done")

        a.label("cp_entry_ok")
        # Save DAT_0001300b bit 0 in R7; set bit 0 for Design Center in emb_ui_ffeb302a
        a.mov_imm32(ADDR_MOVE_FLAGS_3, 14)
        a.movu_b_ind(14, 7)
        a.and_simm8(1, 7)
        a.bset_ind(0, 14)

        # Move to waypoint 0: TL (emb_ui_ffeb3412)
        a.mov_imm4(0, 6)
        a.mov_imm4(0, 1)
        a.bsr_abs(ADDR_EMB_CORNER_TL)
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)

        a.label("cp_draw")
        a.mov_imm32(ADDR_POPUP_ACTIVE, 14)
        a.mov_imm4(0, 1)
        a.mov_b_to_ind(1, 14)    # Clear non-blocking popup flag (0x20B9) before redraw
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_LCD_CLEAR)
        draw_text("s_cp_hdr", 2, 4)
        a.cmp_uimm8(0, 6)
        a.bne_b("cp_l1")
        a.mov_label32("s_cp_tl", 1)
        a.bra_b("cp_ldraw")
        a.label("cp_l1")
        a.cmp_uimm8(1, 6)
        a.bne_b("cp_l2")
        a.mov_label32("s_cp_tr", 1)
        a.bra_b("cp_ldraw")
        a.label("cp_l2")
        a.cmp_uimm8(2, 6)
        a.bne_b("cp_l3")
        a.mov_label32("s_cp_br", 1)
        a.bra_b("cp_ldraw")
        a.label("cp_l3")
        a.cmp_uimm8(3, 6)
        a.bne_b("cp_l4")
        a.mov_label32("s_cp_bl", 1)
        a.bra_b("cp_ldraw")
        a.label("cp_l4")
        a.mov_label32("s_cp_ctr", 1)
        a.label("cp_ldraw")
        a.mov_imm4(1, 2)
        a.mov_uimm8(18, 3)
        a.mov_imm4(4, 4)
        a.bsr_abs(ADDR_LCD_TEXT)
        draw_text("s_cp_ndl", 34, 4)
        draw_text("s_cp_nav", 50, 4)
        a.bsr_lbl("flush_lcd")

        a.label("cp_wait")
        a.bsr_abs(ADDR_POLL_KEY)
        a.cmp_uimm8(KEY_OK, 1)
        a.beq_b("cp_next")
        a.cmp_uimm8(KEY_SET, 1)
        a.beq_w("cp_try_return")
        a.bra_b("cp_wait")

        a.label("cp_next")
        a.mov_imm32(ADDR_PORTD_PIDR, 14)
        a.btst_ind(6, 14)
        a.bne_b("cp_next_needle_ok")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.bra_b("cp_wait")

        a.label("cp_next_needle_ok")
        a.cmp_uimm8(4, 6)
        a.beq_w("cp_try_return")
        a.add_imm4(1, 6)
        a.mov_imm4(0, 1)
        a.cmp_uimm8(1, 6)
        a.bne_b("cp_mv2")
        a.bsr_abs(ADDR_EMB_CORNER_TR)
        a.bra_b("cp_moved")
        a.label("cp_mv2")
        a.cmp_uimm8(2, 6)
        a.bne_b("cp_mv3")
        a.bsr_abs(ADDR_EMB_CORNER_BR)
        a.bra_b("cp_moved")
        a.label("cp_mv3")
        a.cmp_uimm8(3, 6)
        a.bne_b("cp_mv4")
        a.bsr_abs(ADDR_EMB_CORNER_BL)
        a.bra_b("cp_moved")
        a.label("cp_mv4")
        a.bsr_abs(ADDR_EMB_CENTER)
        a.label("cp_moved")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.bra_w("cp_draw")

        a.label("cp_try_return")
        a.mov_imm32(ADDR_PORTD_PIDR, 14)
        a.btst_ind(6, 14)
        a.bne_b("cp_ret_needle_ok")
        a.label("cp_ret_stay")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.bra_w("cp_wait")

        a.label("cp_ret_curpos_fail")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.bra_w("cp_draw")

        a.label("cp_ret_needle_ok")
        a.mov_imm4(0, 1)
        a.bsr_abs(ADDR_EMB_CUR_POS)  # emb_ui_ffeb2b1e(0) -> 1=OK, 0=declined/failed
        a.movu_b_reg(1, 1)
        a.cmp_uimm8(0, 1)
        a.beq_b("cp_ret_curpos_fail")

        # Defensively clear any leftover corner/center bits (DAT_00013008 &= 0x07)
        a.mov_imm32(ADDR_MOVE_FLAGS_0, 14)
        a.movu_b_ind(14, 1)
        a.and_simm8(0x07, 1)
        a.mov_b_to_ind(1, 14)
        # Restore saved DAT_0001300b bit 0 from R7
        a.mov_imm32(ADDR_MOVE_FLAGS_3, 14)
        a.cmp_uimm8(0, 7)
        a.bne_b("cp_rest_bset")
        a.bclr_ind(0, 14)
        a.bra_b("cp_rest_done")
        a.label("cp_rest_bset")
        a.bset_ind(0, 14)
        a.label("cp_rest_done")

        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.bsr_abs(ADDR_EMB_DRAW_MAIN)

        a.label("cp_done")
        a.popm(6, 13)
        a.rts()

    # =========================================================
    # Candidate 5: Diagnostic LCD Overlay + Dual-Slot Fault Capture
    # =========================================================
    diag_emb_addr = 0
    diag_sew_addr = 0
    diag_fault_addr = 0
    if enable_diag_overlay:
        if enable_diag_fault_hook:
            # Hooked at 0xFFE8BCC6 (sys_fs_ffe8bcc6): 0 stack bytes used, R1..R13 preserved.
            # Writes Slot B (0x0001E828 = Last Popup) always, and copies to Slot A (0x0001E810 =
            # Last Critical Fault) when R1 & 0xFF is 0x19, 0x07, or 0x0F.
            diag_fault_addr = a.pc()
            a.label("diag_fault_hook")
            a.mov_imm32(ADDR_DIAG_CRIT_BASE, 14)
            a.mov_imm32(DIAG_MAGIC, 15)
            a.mov_l_to_disp_ind(15, 0x18, 14)      # +0x00: magic "DIAG"
            a.mov_l_ind_sp(15)
            a.mov_l_to_disp_ind(15, 0x1C, 14)      # +0x04: exact caller return PC
            a.mov_b_to_disp_ind(1, 0x20, 14)       # +0x08: R1 code
            a.mov_b_to_disp_ind(2, 0x21, 14)       # +0x09: R2 type
            a.mov_b_to_disp_ind(3, 0x22, 14)       # +0x0A: R3 mode
            for ram_addr, disp in (
                (ADDR_SEW_ENC_EDGES, 0x23),
                (ADDR_SEW_TGT_TIER,  0x24),
                (ADDR_SEW_ACT_TIER,  0x25),
                (ADDR_SEW_STALL_CNT, 0x26),
                (ADDR_OP_MODE,       0x27),
            ):
                a.mov_imm32(ram_addr, 15)
                a.movu_b_ind(15, 15)
                a.mov_b_to_disp_ind(15, disp, 14)
            for ram_addr, disp in (
                (ADDR_SEW_ENC_GAP, 0x28),
                (ADDR_TPU0_TGRB,   0x2A),
            ):
                a.mov_imm32(ram_addr, 15)
                a.movu_w_ind(15, 15)
                a.mov_w_to_disp_ind(15, disp, 14)
            for port_addr, disp in (
                (ADDR_PORTC_PIDR, 0x2C),
                (ADDR_PORT7_PIDR, 0x2D),
                (ADDR_PORT3_PIDR, 0x2E),
                (ADDR_PORTD_PIDR, 0x2F),
            ):
                a.mov_imm32(port_addr, 15)
                a.movu_b_ind(15, 15)
                a.mov_b_to_disp_ind(15, disp, 14)

            a.movu_b_reg(1, 15)
            for code in DIAG_CRIT_CODES:
                a.cmp_uimm8(code, 15)
                a.beq_b("df_copy_crit")
            a.bra_b("df_replay")

            a.label("df_copy_crit")
            for woff in range(0, 24, 4):
                a.mov_l_disp_ind(0x18 + woff, 14, 15)
                a.mov_l_to_disp_ind(15, woff, 14)

            a.label("df_replay")
            a.sub_sp(12)
            a.emit(bytes([0x82, 0x89]))            # MOV.B R1, 0xb[SP] (displaced from 0xFFE8BCC8)
            a.bra_abs(ADDR_HOOK_POPUP_RET)

        # Shared Diagnostic LCD Overlay entry points (K17 'i' in Emb & Sewing Settings)
        diag_emb_addr = a.pc()
        a.label("diag_enter_emb")
        a.pushm(6, 13)
        a.mov_imm4(1, 6)                           # R6 = 1 (Embroidery Settings caller)
        a.bra_b("diag_main")

        diag_sew_addr = a.pc()
        a.label("diag_enter_sew")
        a.pushm(6, 13)
        a.mov_imm4(0, 6)                           # R6 = 0 (Sewing Settings mode 4 caller)

        a.label("diag_main")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.mov_imm4(0, 7)                           # R7 = page (0=Live, 1=Crit, 2=Last)
        a.mov_imm4(0, 11)                          # R11 = auto-refresh cooldown (0=immediate)

        a.label("diag_redraw")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_LCD_CLEAR)
        a.cmp_uimm8(0, 7)
        a.bne_b("diag_chk_p2")
        a.bsr_lbl("diag_draw_page1")
        a.bra_b("diag_flushed")

        a.label("diag_chk_p2")
        a.cmp_uimm8(1, 7)
        a.bne_b("diag_p3")
        a.mov_imm32(ADDR_DIAG_CRIT_BASE, 8)
        a.mov_label32("s_dg_p2", 9)
        a.mov_label32("s_dg_ncrit", 12)
        a.bsr_lbl("diag_draw_fault_slot")
        a.bra_b("diag_flushed")

        a.label("diag_p3")
        a.mov_imm32(ADDR_DIAG_LAST_BASE, 8)
        a.mov_label32("s_dg_p3", 9)
        a.mov_label32("s_dg_nlast", 12)
        a.bsr_lbl("diag_draw_fault_slot")

        a.label("diag_flushed")
        a.bsr_lbl("flush_lcd")

        a.label("diag_wait")
        a.bsr_abs(ADDR_POLL_KEY)
        a.cmp_uimm8(KEY_SET, 1)
        a.beq_b("diag_exit")
        a.cmp_uimm8(KEY_OK, 1)
        a.beq_b("diag_next_page")
        a.cmp_uimm8(KEY_RIGHT, 1)
        a.beq_b("diag_next_page")
        a.cmp_uimm8(KEY_DOWN, 1)
        a.beq_b("diag_next_page")
        a.cmp_uimm8(KEY_LEFT, 1)
        a.beq_b("diag_prev_page")
        a.cmp_uimm8(KEY_UP, 1)
        a.beq_b("diag_prev_page")

        # Idle (no key or non-nav key): auto-refresh Page 1 when live sensors/ADC/PID change
        a.cmp_uimm8(0, 7)
        a.bne_b("diag_wait")
        a.cmp_uimm8(0, 11)
        a.beq_b("diag_poll_live")
        a.sub_imm4(1, 11)
        a.bra_b("diag_wait")

        a.label("diag_poll_live")
        a.bsr_lbl("diag_sensor_sig")
        a.cmp_reg(10, 1)
        a.beq_b("diag_wait")
        a.mov_uimm8(64, 11)                        # Throttle rapid bursts; 1st change is immediate
        a.bra_w("diag_redraw")

        a.label("diag_next_page")
        a.add_imm4(1, 7)
        a.cmp_uimm8(3, 7)
        a.blt_b("diag_page_go")
        a.mov_imm4(0, 7)
        a.bra_b("diag_page_go")

        a.label("diag_prev_page")
        a.cmp_uimm8(0, 7)
        a.bne_b("diag_prev_dec")
        a.mov_imm4(2, 7)
        a.bra_b("diag_page_go")
        a.label("diag_prev_dec")
        a.sub_imm4(1, 7)

        a.label("diag_page_go")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.mov_imm4(0, 11)
        a.bra_w("diag_redraw")

        a.label("diag_exit")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.cmp_uimm8(0, 6)
        a.bne_b("diag_exit_emb")
        a.bsr_lbl("redraw_sew_settings")
        a.bra_b("diag_done")

        a.label("diag_exit_emb")
        a.bsr_abs(ADDR_EMB_DRAW_SET)

        a.label("diag_done")
        a.popm(6, 13)
        a.rts()

        # -----------------------------------------------------
        # Helpers for Candidate 5: live signature, hex format, Page 1 & Fault Slot renderers
        # -----------------------------------------------------
        a.label("diag_sensor_sig")
        a.mov_imm4(0, 1)
        for addr, width in (
            (ADDR_PORTC_PIDR, 1), (ADDR_PORT7_PIDR, 1), (ADDR_PORT3_PIDR, 1), (ADDR_PORTD_PIDR, 1),
            (ADDR_PORT8_PIDR, 1), (ADDR_SEW_SLIDER_SM, 1), (ADDR_SEW_PEDAL_SM, 1),
            (ADDR_TPU0_TGRB, 2), (ADDR_SEW_ENC_EDGES, 1), (ADDR_SEW_TGT_TIER, 1),
            (ADDR_SEW_ACT_TIER, 1), (ADDR_SEW_STALL_CNT, 1), (ADDR_SEW_ENC_GAP, 2),
            (ADDR_HOMING_ST_0, 1), (ADDR_HOMING_ST_1, 1), (ADDR_HOMING_ST_2, 1),
        ):
            a.rotl_imm(5, 1)
            a.mov_imm32(addr, 14)
            if width == 1:
                a.movu_b_ind(14, 2)
            else:
                a.movu_w_ind(14, 2)
            a.xor_reg(2, 1)
        a.rts()

        a.label("dg_emit_nibble")
        # R2 = 0..15 -> writes ASCII hex char into [R14++], leaves R1, R4, R5, R6..R13 intact
        a.and_simm8(0x0F, 2)
        a.cmp_uimm8(10, 2)
        a.blt_b("dg_nib_digit")
        a.mov_uimm8(ord("A") - 10, 3)
        a.add_reg(3, 2)
        a.bra_b("dg_nib_put")
        a.label("dg_nib_digit")
        a.mov_uimm8(ord("0"), 3)
        a.add_reg(3, 2)
        a.label("dg_nib_put")
        a.mov_b_to_ind(2, 14)
        a.add_imm4(1, 14)
        a.rts()

        a.label("dg_emit_hex2")
        a.mov_reg(1, 2)
        a.shlr_imm(4, 2)
        a.bsr_lbl("dg_emit_nibble")
        a.mov_reg(1, 2)
        a.bra_w("dg_emit_nibble")

        a.label("dg_emit_hex4")
        a.mov_reg(1, 4)
        a.shlr_imm(8, 1)
        a.bsr_lbl("dg_emit_hex2")
        a.mov_reg(4, 1)
        a.bra_w("dg_emit_hex2")

        a.label("dg_emit_hex8")
        a.mov_reg(1, 5)
        for _ in range(4):
            a.rotl_imm(8, 5)
            a.mov_reg(5, 1)
            a.bsr_lbl("dg_emit_hex2")
        a.rts()

        def read_u8_hex2(addr: int):
            a.mov_imm32(addr, 15)
            a.movu_b_ind(15, 1)
            a.bsr_lbl("dg_emit_hex2")

        def read_u16_hex4(addr: int):
            a.mov_imm32(addr, 15)
            a.movu_w_ind(15, 1)
            a.bsr_lbl("dg_emit_hex4")

        a.label("diag_draw_page1")
        a.bsr_lbl("diag_sensor_sig")
        a.mov_reg(1, 10)                           # R10 = drawn live signature
        draw_text("s_dg_p1", 2, 4)
        a.add_simm8_sp(-32)

        # y=15: "C:XX 7:XX 3:XX D:XX"
        a.mov_reg(0, 14)
        emit_lit_str("C:")
        read_u8_hex2(ADDR_PORTC_PIDR)
        emit_lit_str(" 7:")
        read_u8_hex2(ADDR_PORT7_PIDR)
        emit_lit_str(" 3:")
        read_u8_hex2(ADDR_PORT3_PIDR)
        emit_lit_str(" D:")
        read_u8_hex2(ADDR_PORTD_PIDR)
        emit_buf_draw(15, 4)

        # y=27: "8:XX A0:XX A1:XX"
        a.mov_reg(0, 14)
        emit_lit_str("8:")
        read_u8_hex2(ADDR_PORT8_PIDR)
        emit_lit_str(" A0:")
        read_u8_hex2(ADDR_SEW_SLIDER_SM)
        emit_lit_str(" A1:")
        read_u8_hex2(ADDR_SEW_PEDAL_SM)
        emit_buf_draw(27, 4)

        # y=39: "P:XXXX E:XX T:XX/XX"
        a.mov_reg(0, 14)
        emit_lit_str("P:")
        read_u16_hex4(ADDR_TPU0_TGRB)
        emit_lit_str(" E:")
        read_u8_hex2(ADDR_SEW_ENC_EDGES)
        emit_lit_str(" T:")
        read_u8_hex2(ADDR_SEW_TGT_TIER)
        emit_lit_str("/")
        read_u8_hex2(ADDR_SEW_ACT_TIER)
        emit_buf_draw(39, 4)

        # y=51: "H:XX/XX/XX OK>SET"
        a.mov_reg(0, 14)
        emit_lit_str("H:")
        read_u8_hex2(ADDR_HOMING_ST_0)
        emit_lit_str("/")
        read_u8_hex2(ADDR_HOMING_ST_1)
        emit_lit_str("/")
        read_u8_hex2(ADDR_HOMING_ST_2)
        emit_lit_str(" OK>SET")
        emit_buf_draw(51, 4)

        a.add_simm8_sp(32)
        a.rts()

        # diag_draw_fault_slot(base=R8, title_cstr=R9, empty_cstr=R12)
        a.label("diag_draw_fault_slot")
        a.mov_reg(9, 1)
        a.mov_imm4(1, 2)
        a.mov_imm4(2, 3)
        a.mov_imm4(4, 4)
        a.bsr_abs(ADDR_LCD_TEXT)

        a.mov_l_ind(8, 1)
        a.cmp_imm32(DIAG_MAGIC, 1)
        a.beq_b("dg_slot_valid")
        a.mov_reg(12, 1)
        a.mov_imm4(1, 2)
        a.mov_uimm8(22, 3)
        a.mov_imm4(4, 4)
        a.bsr_abs(ADDR_LCD_TEXT)
        draw_text("s_dg_nav", 50, 4)
        a.rts()

        a.label("dg_slot_valid")
        a.add_simm8_sp(-32)

        # y=15: "CD:XX T:X M:X OP:XX"
        a.mov_reg(0, 14)
        emit_lit_str("CD:")
        a.movu_b_disp_ind(0x08, 8, 1)
        a.bsr_lbl("dg_emit_hex2")
        emit_lit_str(" T:")
        a.movu_b_disp_ind(0x09, 8, 2)
        a.bsr_lbl("dg_emit_nibble")
        emit_lit_str(" M:")
        a.movu_b_disp_ind(0x0A, 8, 2)
        a.bsr_lbl("dg_emit_nibble")
        emit_lit_str(" OP:")
        a.movu_b_disp_ind(0x0F, 8, 1)
        a.bsr_lbl("dg_emit_hex2")
        emit_buf_draw(15, 4)

        # y=27: "PC:XXXXXXXX E:XX"
        a.mov_reg(0, 14)
        emit_lit_str("PC:")
        a.mov_l_disp_ind(0x04, 8, 1)
        a.bsr_lbl("dg_emit_hex8")
        emit_lit_str(" E:")
        a.movu_b_disp_ind(0x0B, 8, 1)
        a.bsr_lbl("dg_emit_hex2")
        emit_buf_draw(27, 4)

        # y=39: "TG:XX AC:XX ST:XX"
        a.mov_reg(0, 14)
        emit_lit_str("TG:")
        a.movu_b_disp_ind(0x0C, 8, 1)
        a.bsr_lbl("dg_emit_hex2")
        emit_lit_str(" AC:")
        a.movu_b_disp_ind(0x0D, 8, 1)
        a.bsr_lbl("dg_emit_hex2")
        emit_lit_str(" ST:")
        a.movu_b_disp_ind(0x0E, 8, 1)
        a.bsr_lbl("dg_emit_hex2")
        emit_buf_draw(39, 4)

        # y=51: "G:XXXX P:XXXX D:XX"
        a.mov_reg(0, 14)
        emit_lit_str("G:")
        a.movu_w_disp_ind(0x10, 8, 1)
        a.bsr_lbl("dg_emit_hex4")
        emit_lit_str(" P:")
        a.movu_w_disp_ind(0x12, 8, 1)
        a.bsr_lbl("dg_emit_hex4")
        emit_lit_str(" D:")
        a.movu_b_disp_ind(0x17, 8, 1)
        a.bsr_lbl("dg_emit_hex2")
        emit_buf_draw(51, 4)

        a.add_simm8_sp(32)
        a.rts()

    # =========================================================
    # Candidate 8: Opt-in Isolated K41 Fast-Reverse Hook (0xFFE6A12B)
    # =========================================================
    fast_rev_addr = 0
    if enable_fast_reverse:
        fast_rev_addr = a.pc()
        a.label("fast_reverse_hook")
        a.mov_imm32(ADDR_BOOT_FLAGS, 14)
        a.btst_ind(6, 14)
        a.beq_b("fast_rev_done")
        a.movu_b_disp_ind(0x0A, 0, 14)            # local_2 = matrix column 0..6
        a.cmp_uimm8(6, 14)
        a.bne_b("fast_rev_done")
        a.movu_b_disp_ind(0x08, 0, 14)            # col bitmask (0x01 = bit 0 = K41)
        a.cmp_uimm8(1, 14)
        a.bne_b("fast_rev_done")
        a.mov_imm32(ADDR_KEY_DEB_CNT, 14)
        a.movu_b_ind(14, 15)
        a.cmp_uimm8(FAST_REV_SCANS, 15)
        a.ble_b("fast_rev_done")
        a.mov_b_imm_ind(FAST_REV_SCANS, 14)
        a.label("fast_rev_done")
        a.mov_imm32(ADDR_KEY_DEB_CNT, 14)         # displaced MOV.L #0x8f8, R14
        a.bra_abs(ADDR_HOOK_KEYSCAN_RET)

    # =========================================================
    # USB-to-RAM Custom Sewing Pattern Loader (--usb-sew-patterns)
    # =========================================================
    usb_sew_enter_addr = 0
    usb_sew_load_hook_addr = 0
    usb_sew_slew_hook_addr = 0
    if enable_usb_sew_patterns:
        # -----------------------------------------------------
        # Hook 1 trampoline (0xFFE764B1 svc_ffe764b1): preserves R1..R13 & [SP]
        # Restores DAT_0001c74c[182] = 0xFFE071B9 if any stock stitch != 150 selected
        # -----------------------------------------------------
        usb_sew_load_hook_addr = a.pc()
        a.label("usb_sew_load_hook")
        a.mov_imm32(ADDR_SEWPAT_MAGIC, 14)
        a.mov_l_ind(14, 15)
        a.cmp_imm32(SEWPAT_MAGIC, 15)
        a.bne_b("usl_displaced")
        a.movu_b_disp_ind(6, 14, 15)              # R15 = active_idx (+6)
        a.cmp_uimm8(0xFF, 15)
        a.beq_b("usl_displaced")
        a.movu_w_reg(1, 15)
        a.cmp_uimm8(SEW_CUSTOM_SLOT_NUM, 15)      # slot 150?
        a.beq_b("usl_displaced")
        a.mov_uimm8(0xFF, 15)
        a.mov_b_to_disp_ind(15, 6, 14)            # active_idx = 0xFF
        a.mov_imm32(ADDR_STITCH_PTR_150, 14)
        a.mov_l_imm32_ind(STOCK_STITCH_150_PTR, 14)
        a.label("usl_displaced")
        a.sub_sp(8)                               # displaced SUB #8, SP
        a.emit(bytes([0x90, 0x89]))               # displaced MOV.W R1, 6[SP]
        a.bra_abs(ADDR_SEW_LOAD_RET)

        # -----------------------------------------------------
        # Hook 2 trampoline (0xFFE7C71C svc_ffe7c71c): SLEIGH-verified merge @ 0xFFE7C7C5
        # Applies wrap-aware slew speed limits when internal ID == 182 and custom active
        # -----------------------------------------------------
        usb_sew_slew_hook_addr = a.pc()
        a.label("usb_sew_slew_hook")
        a.sub_sp(12)                              # displaced SUB #0xc, SP
        a.emit(bytes([0x91, 0x09]))               # displaced MOV.W R1, 0xa[SP]
        a.movu_w_reg(1, 15)
        a.cmp_uimm8(SEW_CUSTOM_INTERNAL_ID, 15)   # 182 (0xB6)
        a.bne_b("uss_stock")
        a.mov_imm32(ADDR_SEWPAT_MAGIC, 14)
        a.mov_l_ind(14, 15)
        a.cmp_imm32(SEWPAT_MAGIC, 15)
        a.bne_b("uss_stock")
        a.movu_b_disp_ind(6, 14, 15)              # active_idx
        a.cmp_uimm8(0xFF, 15)
        a.beq_b("uss_stock")
        a.movu_b_disp_ind(8, 14, 15)              # active_slew_bight (0..56) -> 6[SP]
        a.mov_b_to_disp_ind(15, 6, 0)
        a.movu_b_disp_ind(9, 14, 15)              # active_slew_feed (0..100) -> 5[SP]
        a.mov_b_to_disp_ind(15, 5, 0)
        a.bra_abs(ADDR_SEW_SLEW_MERGE)
        a.label("uss_stock")
        a.bra_abs(ADDR_SEW_SLEW_RET_NORM)

        # -----------------------------------------------------
        # Helper: usb_sew_pump_once() -> exact emb_ui_ffeafb1e USB host task sequence
        # -----------------------------------------------------
        a.label("usb_sew_pump_once")
        a.bsr_abs(ADDR_USB_TASK_SYS_FS)           # sys_fs_ffe8fc1d()
        a.bsr_abs(ADDR_USB_CHECK_INIT)            # usb_drv_ffebfa9c()
        a.cmp_uimm8(1, 1)
        a.bne_b("us_pump_alt")
        a.bsr_abs(ADDR_USB_TASK_MSC)              # usb_drv_ffec7ffc()
        a.bsr_abs(ADDR_USB_TASK_APP)              # usb_drv_ffeb70f7()
        a.rts()
        a.label("us_pump_alt")
        a.mov_imm4(0, 1)
        a.bsr_abs(ADDR_USB_ALT_IDLE)              # usb_drv_ffeba02f(0)
        a.rts()

        # -----------------------------------------------------
        # Helper: usb_sew_gate_idle() -> R1 = 1 iff motor completely stopped & Needle TDC UP
        # -----------------------------------------------------
        a.label("usb_sew_gate_idle")
        a.bsr_abs(ADDR_CHECK_MODE_READY)
        a.cmp_uimm8(1, 1)
        a.bne_b("usg_fail")
        a.mov_imm32(ADDR_SEW_FLAGS_1EF0, 14)
        a.btst_ind(3, 14)
        a.bne_b("usg_fail")
        a.mov_imm32(ADDR_SEW_ACT_TIER, 14)
        a.movu_b_ind(14, 15)
        a.cmp_uimm8(0, 15)
        a.bne_b("usg_fail")
        a.mov_imm32(ADDR_SEW_FLAGS_1ED9, 14)
        a.movu_b_ind(14, 15)
        a.and_simm8(0x03, 15)
        a.cmp_uimm8(0, 15)
        a.bne_b("usg_fail")
        a.mov_imm32(ADDR_PORTD_PIDR, 14)
        a.btst_ind(6, 14)
        a.beq_b("usg_fail")
        a.mov_imm4(1, 1)
        a.rts()
        a.label("usg_fail")
        a.mov_imm4(0, 1)
        a.rts()

        # -----------------------------------------------------
        # Helper: usb_sew_crc32(ptr=R1, len=R2) -> R1 = IEEE 802.3 CRC32
        # Preserves R6..R13; uses R1..R5, R14, R15.
        # -----------------------------------------------------
        a.label("usb_sew_crc32")
        a.mov_imm32(0xFFFFFFFF, 3)                # R3 = crc = ~0
        a.mov_imm32(CRC32_POLY_REV, 15)           # R15 = 0xEDB88320
        a.label("crc_byte_loop")
        a.cmp_uimm8(0, 2)
        a.beq_b("crc_done")
        a.movu_b_ind(1, 4)
        a.xor_reg(4, 3)
        a.add_imm4(1, 1)
        a.sub_imm4(1, 2)
        a.mov_imm4(8, 5)
        a.label("crc_bit_loop")
        a.mov_reg(3, 14)
        a.and_simm8(1, 14)
        a.shlr_imm(1, 3)
        a.cmp_uimm8(0, 14)
        a.beq_b("crc_no_poly")
        a.xor_reg(15, 3)
        a.label("crc_no_poly")
        a.sub_imm4(1, 5)
        a.bne_b("crc_bit_loop")
        a.bra_b("crc_byte_loop")
        a.label("crc_done")
        a.mov_imm32(0xFFFFFFFF, 14)
        a.xor_reg(14, 3)
        a.mov_reg(3, 1)
        a.rts()

        # -----------------------------------------------------
        # Helper: usb_sew_scale_bight(b_rel=R1, wmax=R2) -> R1
        # Bit-identical to sew_ui_ffe84566 integer scaling with W_base = 28.
        # Preserves R6..R13.
        # -----------------------------------------------------
        a.label("usb_sew_scale_bight")
        a.mov_imm32(1000, 3)
        a.mul_reg(3, 2)                           # R2 = wmax * 1000
        a.mov_uimm8(28, 4)
        a.divu_reg(4, 2)                          # R2 = (wmax * 1000) // 28
        a.mul_reg(2, 1)                           # R1 = prod = b_rel * ratio (signed)
        a.mov_imm4(0, 5)                          # R5 = neg flag
        a.cmp_uimm8(0, 1)
        a.bge_b("usb_sc_pos")
        a.neg_reg(1, 1)
        a.mov_imm4(1, 5)
        a.label("usb_sc_pos")
        a.mov_reg(1, 2)                           # R2 = aprod
        a.divu_reg(3, 1)                          # R1 = q = aprod // 1000
        a.mov_reg(1, 4)
        a.mul_reg(3, 4)                           # R4 = q * 1000
        a.sub_reg(4, 2)                           # R2 = rem = aprod % 1000
        a.mov_imm32(500, 14)
        a.cmp_reg(14, 2)                          # cmp R2 - 500
        a.blt_b("usb_sc_no_rnd")
        a.add_imm4(1, 1)
        a.label("usb_sc_no_rnd")
        a.cmp_uimm8(0, 5)
        a.beq_b("usb_sc_ret")
        a.neg_reg(1, 1)
        a.label("usb_sc_ret")
        a.rts()

        # -----------------------------------------------------
        # Helper: usb_sew_validate_staging(br=R1) -> R1 (0=OK, 2..5=error)
        # Validates SEWMOD.BIN at SEWPAT_STAGING_BUF (0x00003000) before SRAM copy.
        # Stack frame (52 bytes):
        #   0x00[SP]: cur_idx      0x14[SP]: W_max        0x28[SP]: df0
        #   0x04[SP]: count        0x18[SP]: anchor_ref   0x2C[SP]: prev_df
        #   0x08[SP]: dir_ptr      0x1C[SP]: minB         0x30[SP]: total_bytes
        #   0x0C[SP]: rec_ptr      0x20[SP]: maxB
        #   0x10[SP]: N (u32)      0x24[SP]: db0
        # -----------------------------------------------------
        a.label("usb_sew_validate_staging")
        a.pushm(6, 13)
        a.add_simm8_sp(-56)
        a.mov_imm32(SEWPAT_STAGING_BUF, 6)        # R6 = staging base
        a.mov_reg(1, 7)                           # R7 = bytes read

        # Header checks (magic, version, count, flags, total_bytes == br)
        a.mov_l_ind(6, 1)
        a.cmp_imm32(SEWPAT_MAGIC, 1)
        a.bne_w("usb_val_err3")
        a.movu_b_disp_ind(4, 6, 1)
        a.cmp_uimm8(SEWPAT_VERSION, 1)
        a.bne_w("usb_val_err3")
        a.movu_b_disp_ind(5, 6, 8)                # R8 = count
        a.cmp_uimm8(1, 8)
        a.blt_w("usb_val_err3")
        a.cmp_uimm8(SEWPAT_MAX_PATTERNS, 8)
        a.bgt_w("usb_val_err3")
        a.movu_w_disp_ind(6, 6, 1)                # flags == 0
        a.cmp_uimm8(0, 1)
        a.bne_w("usb_val_err3")
        a.mov_l_disp_ind(8, 6, 9)                 # R9 = total_bytes
        a.cmp_reg(9, 7)                           # br == total_bytes
        a.bne_w("usb_val_err2")
        a.mov_imm32(SEWPAT_BANK_MAX_BYTES, 14)
        a.cmp_reg(14, 9)
        a.bgtu_w("usb_val_err2")                  # total_bytes > 6032 -> err2
        a.mov_reg(8, 1)
        a.mov_uimm8(24, 14)
        a.mul_reg(14, 1)
        a.add_imm4(15, 1)
        a.add_imm4(1, 1)                          # 16 + 24*count
        a.cmp_reg(1, 9)
        a.blt_w("usb_val_err2")

        # CRC32 verify with crc slot zeroed transiently
        a.mov_l_disp_ind(12, 6, 10)               # R10 = expected CRC
        a.mov_imm4(0, 14)
        a.mov_l_to_disp_ind(14, 12, 6)
        a.mov_reg(6, 1)
        a.mov_reg(9, 2)
        a.bsr_lbl("usb_sew_crc32")
        a.mov_l_to_disp_ind(10, 12, 6)            # restore CRC in staging
        a.cmp_reg(10, 1)
        a.bne_w("usb_val_err4")

        # Store count, total_bytes, init cur_idx = 0
        a.mov_l_to_disp_ind(8, 0x04, 0)           # count
        a.mov_l_to_disp_ind(9, 0x30, 0)           # total_bytes
        a.mov_imm4(0, 14)
        a.mov_l_to_disp_ind(14, 0x00, 0)          # cur_idx = 0

        a.label("uv_pat_loop")
        a.mov_l_disp_ind(0x00, 0, 1)              # R1 = cur_idx
        a.mov_l_disp_ind(0x04, 0, 2)              # R2 = count
        a.cmp_reg(2, 1)
        a.bge_w("uv_all_ok")

        # dir_ptr = R6 + 16 + cur_idx * 24 -> R7
        a.mov_uimm8(24, 14)
        a.mul_reg(14, 1)
        a.mov_reg(6, 7)
        a.add_imm4(15, 7)
        a.add_imm4(1, 7)
        a.add_reg(1, 7)
        a.mov_l_to_disp_ind(7, 0x08, 0)

        # Validate dir entry metadata + name ASCII
        a.movu_b_disp_ind(23, 7, 1)               # reserved == 0
        a.cmp_uimm8(0, 1)
        a.bne_w("usb_val_err5")
        a.movu_b_disp_ind(22, 7, 1)               # (flags & 0xFC) == 0
        a.and_simm8(0xFC, 1)
        a.cmp_uimm8(0, 1)
        a.bne_w("usb_val_err5")

        # Check dir[0..11]: >=1 printable ASCII, NUL terminated
        a.mov_imm4(0, 2)                          # seen_nul
        a.mov_imm4(0, 3)                          # len before NUL
        a.mov_reg(7, 14)
        a.mov_imm4(12, 4)
        a.label("uv_name_chk")
        a.movu_b_ind(14, 5)
        a.cmp_uimm8(0, 5)
        a.bne_b("uv_name_nz")
        a.mov_imm4(1, 2)
        a.bra_b("uv_name_next")
        a.label("uv_name_nz")
        a.cmp_uimm8(0, 2)
        a.bne_w("usb_val_err5")                   # non-zero after NUL -> err5
        a.cmp_uimm8(0x20, 5)
        a.blt_w("usb_val_err5")
        a.cmp_uimm8(0x7E, 5)
        a.bgt_w("usb_val_err5")
        a.add_imm4(1, 3)
        a.label("uv_name_next")
        a.add_imm4(1, 14)
        a.sub_imm4(1, 4)
        a.bne_b("uv_name_chk")
        a.cmp_uimm8(0, 2)
        a.beq_w("usb_val_err5")                   # no NUL terminator
        a.cmp_uimm8(0, 3)
        a.beq_w("usb_val_err5")                   # empty name

        # Offsets & N checks
        a.movu_w_disp_ind(16, 7, 8)               # R8 = N
        a.cmp_uimm8(1, 8)
        a.blt_w("usb_val_err5")
        a.cmp_uimm8(SEWPAT_MAX_STITCHES, 8)
        a.bgtu_w("usb_val_err5")
        a.mov_l_to_disp_ind(8, 0x10, 0)

        a.movu_w_disp_ind(12, 7, 9)               # R9 = data_offset
        a.mov_l_disp_ind(0x04, 0, 1)
        a.mov_uimm8(24, 14)
        a.mul_reg(14, 1)
        a.add_imm4(15, 1)
        a.add_imm4(1, 1)                          # min_off = 16 + 24*count
        a.cmp_reg(1, 9)
        a.blt_w("usb_val_err5")
        a.movu_w_disp_ind(14, 7, 10)              # R10 = data_len
        a.mov_reg(8, 1)
        a.shll_imm(1, 1)
        a.add_imm4(11, 1)
        a.add_imm4(11, 1)                         # 22 + 2*N
        a.cmp_reg(1, 10)
        a.bne_w("usb_val_err5")
        a.mov_reg(9, 1)
        a.add_reg(10, 1)
        a.mov_l_disp_ind(0x30, 0, 2)              # total_bytes
        a.cmp_reg(2, 1)
        a.bgtu_w("usb_val_err5")

        # rec_ptr = R6 + data_offset -> R9
        a.add_reg(6, 9)
        a.mov_l_to_disp_ind(9, 0x0C, 0)

        # Validate 22-byte native header @ R9
        a.movu_b_disp_ind(0, 9, 1)
        a.cmp_uimm8(0, 1)
        a.bne_w("usb_val_err5")
        a.movu_b_disp_ind(1, 9, 1)
        a.cmp_uimm8(1, 1)
        a.bne_w("usb_val_err5")
        a.movu_b_disp_ind(2, 9, 1)
        a.cmp_uimm8(2, 1)
        a.bne_w("usb_val_err5")
        a.movu_b_disp_ind(8, 9, 1)                # de1 == 0x15
        a.cmp_uimm8(0x15, 1)
        a.bne_w("usb_val_err5")
        a.movu_b_disp_ind(17, 9, 1)               # de3 == 1
        a.cmp_uimm8(1, 1)
        a.bne_w("usb_val_err5")
        a.movu_b_disp_ind(20, 9, 1)               # de4 == 0
        a.cmp_uimm8(0, 1)
        a.bne_w("usb_val_err5")
        a.movu_b_disp_ind(21, 9, 1)               # de5 == 0
        a.cmp_uimm8(0, 1)
        a.bne_w("usb_val_err5")

        # u16_be(rec+14) == 0x7D0B (df0=1000, dd9=11)
        a.movu_b_disp_ind(14, 9, 1)
        a.shll_imm(8, 1)
        a.movu_b_disp_ind(15, 9, 2)
        a.or_reg(2, 1)
        a.cmp_imm32(0x7D0B, 1)
        a.bne_w("usb_val_err5")

        # u16_be(rec+18) == 2*N + 2
        a.movu_b_disp_ind(18, 9, 1)
        a.shll_imm(8, 1)
        a.movu_b_disp_ind(19, 9, 2)
        a.or_reg(2, 1)
        a.mov_reg(8, 2)
        a.shll_imm(1, 2)
        a.add_imm4(2, 2)
        a.cmp_reg(2, 1)
        a.bne_w("usb_val_err5")

        # rec[16]: (b & 7) in {0, 2}; tens_idx = b >> 3 <= 8 and != 7
        a.movu_b_disp_ind(16, 9, 1)
        a.mov_reg(1, 2)
        a.and_simm8(0x07, 2)
        a.cmp_uimm8(0, 2)
        a.beq_b("uv_b16_lo_ok")
        a.cmp_uimm8(2, 2)
        a.bne_w("usb_val_err5")
        a.label("uv_b16_lo_ok")
        a.shlr_imm(3, 1)
        a.cmp_uimm8(7, 1)
        a.beq_w("usb_val_err5")
        a.cmp_uimm8(8, 1)
        a.bgt_w("usb_val_err5")

        # u16_be(rec+3) -> da7_lo, L_def (R10), W_def (R11)
        a.movu_b_disp_ind(3, 9, 1)
        a.shll_imm(8, 1)
        a.movu_b_disp_ind(4, 9, 2)
        a.or_reg(2, 1)
        a.mov_reg(1, 11)
        a.and_simm8(0x7F, 11)                     # W_def <= 28
        a.cmp_uimm8(28, 11)
        a.bgt_w("usb_val_err5")
        a.mov_reg(1, 10)
        a.shlr_imm(7, 10)
        a.and_simm8(0x3F, 10)                     # L_def <= 50
        a.cmp_uimm8(50, 10)
        a.bgt_w("usb_val_err5")
        a.shlr_imm(13, 1)                         # da7_lo in {0, 4, 6}
        a.cmp_uimm8(0, 1)
        a.beq_b("uv_da7_ok")
        a.cmp_uimm8(4, 1)
        a.beq_b("uv_da7_ok")
        a.cmp_uimm8(6, 1)
        a.bne_w("usb_val_err5")
        a.label("uv_da7_ok")

        # u24_be(rec+5..7): L_min, L_max, L_base==50, L_thresh==0
        a.movu_b_disp_ind(5, 9, 1)
        a.shll_imm(15, 1)
        a.shll_imm(1, 1)
        a.movu_b_disp_ind(6, 9, 2)
        a.shll_imm(8, 2)
        a.or_reg(2, 1)
        a.movu_b_disp_ind(7, 9, 2)
        a.or_reg(2, 1)
        a.mov_reg(1, 2)
        a.and_simm8(0x3F, 2)                      # L_thresh == 0
        a.cmp_uimm8(0, 2)
        a.bne_w("usb_val_err5")
        a.shlr_imm(6, 1)
        a.mov_reg(1, 2)
        a.and_simm8(0x3F, 2)                      # L_base == 50
        a.cmp_uimm8(50, 2)
        a.bne_w("usb_val_err5")
        a.shlr_imm(6, 1)
        a.mov_reg(1, 2)
        a.and_simm8(0x3F, 2)                      # L_max
        a.shlr_imm(6, 1)
        a.and_simm8(0x3F, 1)                      # L_min
        a.cmp_reg(10, 1)                          # L_min <= L_def
        a.bgt_w("usb_val_err5")
        a.cmp_reg(2, 10)                          # L_def <= L_max
        a.bgt_w("usb_val_err5")
        a.cmp_uimm8(50, 2)                        # L_max <= 50
        a.bgt_w("usb_val_err5")

        # u32_be(rec+9..12): W_min, W_max, W_base==28, W_step==2, anchor<=2, da9<=3, bit0==0
        a.movu_b_disp_ind(9, 9, 1)
        a.shll_imm(8, 1)
        a.movu_b_disp_ind(10, 9, 2)
        a.or_reg(2, 1)
        a.shll_imm(8, 1)
        a.movu_b_disp_ind(11, 9, 2)
        a.or_reg(2, 1)
        a.shll_imm(8, 1)
        a.movu_b_disp_ind(12, 9, 2)
        a.or_reg(2, 1)

        a.mov_reg(1, 2)
        a.and_simm8(0x11, 2)                      # bit 0 == 0, bit 4 == 0
        a.cmp_uimm8(0, 2)
        a.bne_w("usb_val_err5")
        a.shlr_imm(1, 1)
        a.mov_reg(1, 2)
        a.and_simm8(0x07, 2)                      # R2 = da9 (0..3)
        a.cmp_uimm8(3, 2)
        a.bgt_w("usb_val_err5")
        a.shlr_imm(4, 1)
        a.mov_reg(1, 3)
        a.and_simm8(0x03, 3)                      # R3 = anchor (0..2)
        a.cmp_uimm8(2, 3)
        a.bgt_w("usb_val_err5")
        a.shlr_imm(2, 1)
        a.mov_reg(1, 4)
        a.and_simm8(0x0F, 4)                      # W_step == 2
        a.cmp_uimm8(2, 4)
        a.bne_w("usb_val_err5")
        a.shlr_imm(4, 1)
        a.mov_reg(1, 4)
        a.and_simm8(0x7F, 4)                      # W_base == 28
        a.cmp_uimm8(28, 4)
        a.bne_w("usb_val_err5")
        a.shlr_imm(7, 1)
        a.mov_reg(1, 4)
        a.and_simm8(0x7F, 4)                      # R4 = W_max
        a.shlr_imm(7, 1)
        a.and_simm8(0x7F, 1)                      # R1 = W_min
        a.cmp_reg(11, 1)                          # W_min <= W_def
        a.bgt_w("usb_val_err5")
        a.cmp_reg(4, 11)                          # W_def <= W_max
        a.bgt_w("usb_val_err5")
        a.cmp_uimm8(28, 4)                        # W_max <= 28
        a.bgt_w("usb_val_err5")

        # Save W_max -> 0x14[SP], anchor_ref (mode 0..2 temporarily) -> 0x18[SP], dir_da9 -> check
        a.mov_l_to_disp_ind(4, 0x14, 0)
        a.mov_l_to_disp_ind(3, 0x18, 0)
        a.movu_b_disp_ind(22, 7, 14)              # dir[22] bit 0 must match da9 bit 0
        a.xor_reg(2, 14)
        a.and_simm8(1, 14)
        a.cmp_uimm8(0, 14)
        a.bne_w("usb_val_err5")

        # startB = s8(rec[13]) in [-28, 28]
        a.mov_b_disp_ind(13, 9, 10)               # R10 = curB = startB
        a.cmp_simm8(-28, 10)
        a.blt_w("usb_val_err5")
        a.cmp_simm8(28, 10)
        a.bgt_w("usb_val_err5")
        a.mov_l_to_disp_ind(10, 0x1C, 0)          # minB = startB
        a.mov_l_to_disp_ind(10, 0x20, 0)          # maxB = startB

        # Walk N stitch records (k=0..N-1) @ rec+22
        # R11 = max_bight_jump, R12 = max_feed_swing, R13 = ptr = rec + 22
        a.mov_imm4(0, 11)
        a.mov_imm4(0, 12)
        a.mov_reg(9, 13)
        a.add_imm4(11, 13)
        a.add_imm4(11, 13)
        a.mov_imm4(0, 3)                          # R3 = k = 0
        # Save da9 & R2 before loop -> use 0x28..0x2C on stack; store da9 in 0x18? Wait use upper slot?
        # Wait: let's store da9 in dir-check later or push? Wait we already verified dir[22] & 1 == da9 & 1!
        # Let's keep k in R3, N in R8, ptr in R13, curB in R10, maxBjump in R11, maxFswing in R12.
        a.label("uv_st_loop")
        a.mov_b_disp_ind(0, 13, 4)                # R4 = db (s8)
        a.mov_b_disp_ind(1, 13, 5)                # R5 = df (s8)
        a.cmp_simm8(-128, 4)                      # forbid 0x80 control escape!
        a.beq_w("usb_val_err5")
        a.cmp_simm8(-56, 4)
        a.blt_w("usb_val_err5")
        a.cmp_simm8(56, 4)
        a.bgt_w("usb_val_err5")
        a.cmp_simm8(-50, 5)
        a.blt_w("usb_val_err5")
        a.cmp_simm8(50, 5)
        a.bgt_w("usb_val_err5")

        a.add_reg(4, 10)                          # curB += db
        a.cmp_simm8(-28, 10)
        a.blt_w("usb_val_err5")
        a.cmp_simm8(28, 10)
        a.bgt_w("usb_val_err5")

        # Update minB / maxB
        a.mov_l_disp_ind(0x1C, 0, 14)
        a.cmp_reg(14, 10)
        a.bge_b("uv_not_minb")
        a.mov_l_to_disp_ind(10, 0x1C, 0)
        a.label("uv_not_minb")
        a.mov_l_disp_ind(0x20, 0, 14)
        a.cmp_reg(14, 10)
        a.ble_b("uv_not_maxb")
        a.mov_l_to_disp_ind(10, 0x20, 0)
        a.label("uv_not_maxb")

        # max_bight_jump = max(max_bight_jump, |db|)
        a.mov_reg(4, 1)
        a.cmp_uimm8(0, 1)
        a.bge_b("uv_abs_db")
        a.neg_reg(1, 1)
        a.label("uv_abs_db")
        a.cmp_reg(11, 1)
        a.ble_b("uv_not_bj")
        a.mov_reg(1, 11)
        a.label("uv_not_bj")

        # k == 0 -> save db0, df0; else feed swing |df - prev_df|
        a.cmp_uimm8(0, 3)
        a.bne_b("uv_k_gt0")
        a.mov_l_to_disp_ind(4, 0x24, 0)           # db0
        a.mov_l_to_disp_ind(5, 0x28, 0)           # df0
        a.bra_b("uv_st_next")
        a.label("uv_k_gt0")
        a.mov_l_disp_ind(0x2C, 0, 1)              # prev_df
        a.mov_reg(5, 2)
        a.sub_reg(1, 2)                           # df - prev_df
        a.cmp_uimm8(0, 2)
        a.bge_b("uv_abs_df")
        a.neg_reg(2, 2)
        a.label("uv_abs_df")
        a.cmp_reg(12, 2)
        a.ble_b("uv_st_next")
        a.mov_reg(2, 12)
        a.label("uv_st_next")
        a.mov_l_to_disp_ind(5, 0x2C, 0)           # prev_df = df
        a.add_imm4(2, 13)
        a.add_imm4(1, 3)
        a.cmp_reg(8, 3)
        a.blt_w("uv_st_loop")

        # After loop: R4 = last db, R5 = last df, R10 = end curB, R11 = max_bj, R12 = max_fs
        a.mov_l_disp_ind(0x0C, 0, 9)              # restore R9 = rec_ptr
        a.mov_b_disp_ind(13, 9, 1)                # R1 = startB
        a.movu_b_disp_ind(22, 7, 14)              # dir[22] bit 0 == single_motif_stop
        a.and_simm8(1, 14)
        a.cmp_uimm8(0, 14)
        a.bne_b("uv_slew_clamped")

        # Repeating motif (da9 & 1 == 0): curB must equal startB!
        a.cmp_reg(1, 10)
        a.bne_w("usb_val_err5")
        # Wrap feed swing |df0 - df_{N-1}|
        a.mov_l_disp_ind(0x28, 0, 2)
        a.sub_reg(5, 2)
        a.cmp_uimm8(0, 2)
        a.bge_b("uv_abs_wdf")
        a.neg_reg(2, 2)
        a.label("uv_abs_wdf")
        a.cmp_reg(12, 2)
        a.ble_b("uv_wrap_b")
        a.mov_reg(2, 12)
        a.label("uv_wrap_b")
        # Wrap bight jump |db0 - db_{N-1}|
        a.mov_l_disp_ind(0x24, 0, 2)
        a.sub_reg(4, 2)
        a.cmp_uimm8(0, 2)
        a.bge_b("uv_abs_wdb")
        a.neg_reg(2, 2)
        a.label("uv_abs_wdb")
        a.cmp_reg(11, 2)
        a.ble_b("uv_slew_clamped")
        a.mov_reg(2, 11)

        a.label("uv_slew_clamped")
        a.cmp_uimm8(56, 11)
        a.ble_b("uv_bj_cap_ok")
        a.mov_uimm8(56, 11)
        a.label("uv_bj_cap_ok")
        a.cmp_uimm8(100, 12)
        a.ble_b("uv_fs_cap_ok")
        a.mov_uimm8(100, 12)
        a.label("uv_fs_cap_ok")
        a.movu_b_disp_ind(20, 7, 1)               # dir[20] == slew_b
        a.cmp_reg(11, 1)
        a.bne_w("usb_val_err5")
        a.movu_b_disp_ind(21, 7, 1)               # dir[21] == slew_f
        a.cmp_reg(12, 1)
        a.bne_w("usb_val_err5")

        # Resolve anchor_ref from 0x18[SP] (0->0, 1->minB, 2->maxB), store back in 0x18[SP]
        a.mov_l_disp_ind(0x18, 0, 1)
        a.mov_imm4(0, 14)
        a.cmp_uimm8(0, 1)
        a.beq_b("uv_anc_set")
        a.mov_l_disp_ind(0x1C, 0, 14)
        a.cmp_uimm8(1, 1)
        a.beq_b("uv_anc_set")
        a.mov_l_disp_ind(0x20, 0, 14)
        a.label("uv_anc_set")
        a.mov_l_to_disp_ind(14, 0x18, 0)          # 0x18[SP] = anchor_ref

        # Second pass: compute comp_max_abs at W_max (checking startB + k=0..N-1)
        a.mov_b_disp_ind(13, 9, 10)               # R10 = curB = startB
        a.mov_reg(10, 1)
        a.sub_reg(14, 1)
        a.mov_l_disp_ind(0x14, 0, 2)
        a.bsr_lbl("usb_sew_scale_bight")
        a.mov_l_disp_ind(0x18, 0, 14)
        a.add_reg(14, 1)                          # scaled startB
        a.cmp_simm8(-28, 1)
        a.blt_w("usb_val_err5")
        a.cmp_simm8(28, 1)
        a.bgt_w("usb_val_err5")
        a.cmp_uimm8(0, 1)
        a.bge_b("uv_sb_abs")
        a.neg_reg(1, 1)
        a.label("uv_sb_abs")
        a.mov_reg(1, 11)                          # R11 = comp_max_abs
        a.mov_reg(9, 13)
        a.add_imm4(11, 13)
        a.add_imm4(11, 13)
        a.mov_reg(8, 12)                          # R12 = remaining N
        a.label("uv_sc_loop")
        a.mov_b_ind(13, 4)
        a.add_reg(4, 10)                          # curB += db
        a.mov_l_disp_ind(0x18, 0, 14)
        a.mov_reg(10, 1)
        a.sub_reg(14, 1)
        a.mov_l_disp_ind(0x14, 0, 2)
        a.bsr_lbl("usb_sew_scale_bight")
        a.mov_l_disp_ind(0x18, 0, 14)
        a.add_reg(14, 1)
        a.cmp_simm8(-28, 1)
        a.blt_w("usb_val_err5")
        a.cmp_simm8(28, 1)
        a.bgt_w("usb_val_err5")
        a.cmp_uimm8(0, 1)
        a.bge_b("uv_sc_abs")
        a.neg_reg(1, 1)
        a.label("uv_sc_abs")
        a.cmp_reg(11, 1)
        a.ble_b("uv_sc_next")
        a.mov_reg(1, 11)
        a.label("uv_sc_next")
        a.add_imm4(2, 13)
        a.sub_imm4(1, 12)
        a.bne_b("uv_sc_loop")

        # Verify dir[18] == comp_max_abs, straight_plate bit, and dir[19] max_twin_mm10
        a.movu_b_disp_ind(18, 7, 1)
        a.cmp_reg(11, 1)
        a.bne_w("usb_val_err5")
        a.mov_imm4(0, 2)                          # expected straight_plate_ok bit (2 if comp_max_abs==0)
        a.cmp_uimm8(0, 11)
        a.bne_b("uv_sp_nz")
        a.mov_imm4(2, 2)
        a.label("uv_sp_nz")
        a.movu_b_disp_ind(22, 7, 1)
        a.and_simm8(2, 1)
        a.cmp_reg(2, 1)
        a.bne_w("usb_val_err5")

        # Expected max_twin_mm10 from comp_max_abs
        a.mov_imm4(0, 2)
        a.cmp_uimm8(4, 11)
        a.bgt_b("uv_tn_12")
        a.mov_uimm8(60, 2)
        a.bra_b("uv_tn_chk")
        a.label("uv_tn_12")
        a.cmp_uimm8(12, 11)
        a.bgt_b("uv_tn_16")
        a.mov_uimm8(40, 2)
        a.bra_b("uv_tn_chk")
        a.label("uv_tn_16")
        a.cmp_uimm8(16, 11)
        a.bgt_b("uv_tn_18")
        a.mov_uimm8(30, 2)
        a.bra_b("uv_tn_chk")
        a.label("uv_tn_18")
        a.cmp_uimm8(18, 11)
        a.bgt_b("uv_tn_20")
        a.mov_uimm8(25, 2)
        a.bra_b("uv_tn_chk")
        a.label("uv_tn_20")
        a.cmp_uimm8(20, 11)
        a.bgt_b("uv_tn_21")
        a.mov_uimm8(20, 2)
        a.bra_b("uv_tn_chk")
        a.label("uv_tn_21")
        a.cmp_uimm8(21, 11)
        a.bgt_b("uv_tn_chk")
        a.mov_uimm8(16, 2)
        a.label("uv_tn_chk")
        a.movu_b_disp_ind(19, 7, 1)
        a.cmp_reg(2, 1)
        a.bne_w("usb_val_err5")

        # cur_idx++
        a.mov_l_disp_ind(0x00, 0, 1)
        a.add_imm4(1, 1)
        a.mov_l_to_disp_ind(1, 0x00, 0)
        a.bra_w("uv_pat_loop")

        a.label("uv_all_ok")
        a.mov_imm4(0, 1)
        a.bra_b("usb_val_ret")
        a.label("usb_val_err2")
        a.mov_imm4(2, 1)
        a.bra_b("usb_val_ret")
        a.label("usb_val_err3")
        a.mov_imm4(3, 1)
        a.bra_b("usb_val_ret")
        a.label("usb_val_err4")
        a.mov_imm4(4, 1)
        a.bra_b("usb_val_ret")
        a.label("usb_val_err5")
        a.mov_imm4(5, 1)
        a.label("usb_val_ret")
        a.add_simm8_sp(56)
        a.popm(6, 13)
        a.rts()

        # -----------------------------------------------------
        # Main Entry: usb_sew_enter() @ Mode 4 K23 (0xFFE03254)
        # -----------------------------------------------------
        usb_sew_enter_addr = a.pc()
        a.label("usb_sew_enter")
        a.pushm(6, 13)
        a.bsr_lbl("usb_sew_gate_idle")
        a.cmp_uimm8(1, 1)
        a.beq_b("us_entry_ok")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.bra_w("us_ret_clean")

        a.label("us_entry_ok")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.mov_imm32(ADDR_SEWPAT_CTRL, 6)          # R6 = 0x0001E840
        a.mov_l_ind(6, 1)
        a.cmp_imm32(SEWPAT_MAGIC, 1)
        a.bne_b("usb_sew_load_from_usb")
        a.movu_b_disp_ind(5, 6, 1)                # pattern_count
        a.cmp_uimm8(1, 1)
        a.blt_b("usb_sew_load_from_usb")
        a.cmp_uimm8(SEWPAT_MAX_PATTERNS, 1)
        a.bgt_b("usb_sew_load_from_usb")
        a.bra_w("usb_sew_ui_loop")

        # -----------------------------------------------------
        # Fresh USB Load / Reload Flow (Adj. 1 + Adj. 2 + Adj. 3)
        # -----------------------------------------------------
        a.label("usb_sew_load_from_usb")
        # Adj. 1: if custom active, immediately reset pointer #150 & load stock #1
        a.mov_imm32(ADDR_SEWPAT_CTRL, 6)
        a.movu_b_disp_ind(6, 6, 1)                # +6 = active_idx
        a.cmp_uimm8(0xFF, 1)
        a.beq_b("usl_clear_ctrl")
        a.mov_uimm8(0xFF, 14)
        a.mov_b_to_disp_ind(14, 6, 6)
        a.mov_imm32(ADDR_STITCH_PTR_150, 14)
        a.mov_l_imm32_ind(STOCK_STITCH_150_PTR, 14)
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_SEW_STITCH_LOAD)           # svc_ffe764b1(1)
        a.mov_imm32(ADDR_SEWPAT_CTRL, 6)

        # Invalidate 32-bit SRAM magic BEFORE touching bank
        a.label("usl_clear_ctrl")
        a.mov_imm4(0, 14)
        a.mov_l_to_disp_ind(14, 0, 6)             # magic = 0
        a.mov_b_to_disp_ind(14, 5, 6)             # count = 0
        a.mov_b_to_disp_ind(14, 8, 6)             # slew_b = 0
        a.mov_b_to_disp_ind(14, 9, 6)             # slew_f = 0
        a.mov_b_to_disp_ind(14, 10, 6)            # max_bight = 0
        a.mov_b_to_disp_ind(14, 11, 6)            # last_err = 0
        a.mov_uimm8(0xFF, 14)
        a.mov_b_to_disp_ind(14, 6, 6)             # active_idx = 0xFF

        # Show LOADING screen
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_LCD_CLEAR)
        draw_text("s_usb_load1", 16, 4)
        draw_text("s_usb_load2", 34, 4)
        a.bsr_lbl("flush_lcd")

        # Adj. 2: drain pending USB attach/detach events (64 iterations always)
        a.mov_uimm8(64, 7)
        a.label("usl_drain_loop")
        a.bsr_lbl("usb_sew_pump_once")
        a.sub_imm4(1, 7)
        a.bne_b("usl_drain_loop")

        # If unmounted & detached, pump up to 1500 ms allowing SET cancel
        a.mov_imm32(1500, 7)
        a.label("usl_wait_usb")
        a.mov_imm32(ADDR_FATFS_MOUNT_PTR, 14)
        a.mov_l_ind(14, 1)
        a.cmp_uimm8(0, 1)
        a.bne_b("usl_usb_ready")
        a.mov_imm32(ADDR_USB_MSC_DISCONN, 14)
        a.movu_w_ind(14, 1)
        a.cmp_uimm8(0, 1)
        a.beq_b("usl_usb_ready")
        a.bsr_abs(ADDR_POLL_KEY)
        a.cmp_uimm8(KEY_SET, 1)
        a.beq_w("usl_cancel_exit")
        a.bsr_lbl("usb_sew_pump_once")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_DELAY_MS)
        a.sub_imm4(1, 7)
        a.bne_b("usl_wait_usb")

        # Re-check: if STILL both unmounted & MSC disconnected -> NO USB
        a.mov_imm32(ADDR_FATFS_MOUNT_PTR, 14)
        a.mov_l_ind(14, 1)
        a.cmp_uimm8(0, 1)
        a.bne_b("usl_usb_ready")
        a.mov_imm32(ADDR_USB_MSC_DISCONN, 14)
        a.movu_w_ind(14, 1)
        a.cmp_uimm8(0, 1)
        a.beq_b("usl_usb_ready")
        a.mov_imm4(1, 14)
        a.mov_b_to_disp_ind(14, 11, 6)
        a.mov_label32("s_usb_err_no", 8)
        a.bra_w("usl_show_err")

        a.label("usl_usb_ready")
        # Force clean FatFs unmount + remount to flush stale FAT caches across stick swaps
        a.mov_imm4(0, 1)
        a.mov_imm4(0, 2)
        a.bsr_abs(ADDR_FATFS_MOUNT)               # f_mount(0, NULL)
        a.mov_imm4(0, 1)
        a.mov_imm32(ADDR_FATFS_WORK, 2)
        a.bsr_abs(ADDR_FATFS_MOUNT)               # f_mount(0, &FatFs[0])

        # f_open(&FIL, u"0:/SEWMOD.BIN", FA_READ=1)
        a.mov_imm32(ADDR_FATFS_FIL, 1)
        a.mov_label32("wpath_sewmod", 2)
        a.mov_imm4(1, 3)
        a.bsr_abs(ADDR_FATFS_OPEN)
        a.cmp_uimm8(0, 1)
        a.beq_b("usl_open_ok")
        a.mov_imm4(1, 14)
        a.mov_b_to_disp_ind(14, 11, 6)
        a.mov_label32("s_usb_err_no", 8)
        a.bra_w("usl_show_err")

        a.label("usl_open_ok")
        a.sub_sp(8)                               # 0[SP]=br1 (u16), 4[SP]=br2 (u16)
        a.mov_imm4(0, 14)
        a.mov_l_to_disp_ind(14, 0, 0)
        a.mov_l_to_disp_ind(14, 4, 0)
        a.mov_imm32(ADDR_FATFS_FIL, 1)
        a.mov_imm32(SEWPAT_STAGING_BUF, 2)
        a.mov_imm32(SEWPAT_BANK_MAX_BYTES, 3)
        a.mov_reg(0, 4)                           # &br1
        a.bsr_abs(ADDR_FATFS_READ)
        a.mov_reg(1, 7)                           # R7 = FRESULT1
        a.movu_w_disp_ind(0, 0, 8)                # R8 = br1
        a.cmp_uimm8(0, 7)
        a.bne_b("usl_skip_probe")
        a.mov_imm32(ADDR_FATFS_FIL, 1)
        a.mov_imm32(SEWPAT_STAGING_EOF, 2)
        a.mov_imm4(1, 3)
        a.mov_reg(0, 4)
        a.add_imm4(4, 4)                          # &br2
        a.bsr_abs(ADDR_FATFS_READ)
        a.mov_reg(1, 9)                           # R9 = FRESULT2
        a.movu_w_disp_ind(4, 0, 10)               # R10 = br2
        a.label("usl_skip_probe")
        a.add_sp(8)
        a.mov_imm32(ADDR_FATFS_FIL, 1)
        a.bsr_abs(ADDR_FATFS_CLOSE)

        a.cmp_uimm8(0, 7)
        a.bne_b("usl_rd_err")
        a.cmp_uimm8(0, 9)
        a.bne_b("usl_rd_err")
        a.cmp_uimm8(0, 10)
        a.beq_b("usl_size_ok")
        a.mov_imm4(2, 14)
        a.mov_b_to_disp_ind(14, 11, 6)
        a.mov_label32("s_usb_err_big", 8)
        a.bra_w("usl_show_err")
        a.label("usl_rd_err")
        a.mov_imm4(2, 14)
        a.mov_b_to_disp_ind(14, 11, 6)
        a.mov_label32("s_usb_err_rd", 8)
        a.bra_w("usl_show_err")

        a.label("usl_size_ok")
        a.mov_reg(8, 1)
        a.bsr_lbl("usb_sew_validate_staging")
        a.cmp_uimm8(0, 1)
        a.beq_b("usl_commit_sram")
        a.mov_b_to_disp_ind(1, 11, 6)             # last_err = R1
        a.cmp_uimm8(4, 1)
        a.bne_b("usl_err_not_crc")
        a.mov_label32("s_usb_err_crc", 8)
        a.bra_w("usl_show_err")
        a.label("usl_err_not_crc")
        a.cmp_uimm8(2, 1)
        a.bne_b("usl_err_not_sz")
        a.mov_label32("s_usb_err_sz", 8)
        a.bra_w("usl_show_err")
        a.label("usl_err_not_sz")
        a.mov_label32("s_usb_err_bad", 8)
        a.bra_w("usl_show_err")

        # Validated! Copy staging[0..total_bytes-1] -> 0x0001E870.. and write magic LAST
        a.label("usl_commit_sram")
        a.mov_imm32(SEWPAT_STAGING_BUF, 1)
        a.mov_imm32(ADDR_SEWPAT_BANK, 2)
        a.mov_reg(8, 3)
        a.label("usl_copy_loop")
        a.movu_b_ind(1, 14)
        a.mov_b_to_ind(14, 2)
        a.add_imm4(1, 1)
        a.add_imm4(1, 2)
        a.sub_imm4(1, 3)
        a.bne_b("usl_copy_loop")

        a.mov_imm4(SEWPAT_VERSION, 14)
        a.mov_b_to_disp_ind(14, 4, 6)             # +4 ver
        a.mov_imm32(ADDR_SEWPAT_BANK, 14)
        a.movu_b_disp_ind(5, 14, 15)              # pattern_count
        a.mov_b_to_disp_ind(15, 5, 6)             # +5 count
        a.mov_uimm8(0xFF, 14)
        a.mov_b_to_disp_ind(14, 6, 6)             # +6 active_idx = 0xFF
        a.mov_imm4(0, 14)
        a.mov_b_to_disp_ind(14, 7, 6)             # +7 cursor = 0
        a.mov_b_to_disp_ind(14, 8, 6)             # +8 slew_b = 0
        a.mov_b_to_disp_ind(14, 9, 6)             # +9 slew_f = 0
        a.mov_b_to_disp_ind(14, 10, 6)            # +10 max_b = 0
        a.mov_b_to_disp_ind(14, 11, 6)            # +11 last_err = 0
        a.mov_l_to_disp_ind(8, 12, 6)             # +12 total_bytes
        a.mov_imm32(SEWPAT_MAGIC, 14)
        a.mov_l_to_disp_ind(14, 0, 6)             # magic written LAST!
        a.bra_b("usb_sew_ui_loop")

        a.label("usl_cancel_exit")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.bsr_lbl("redraw_sew_settings")
        a.bra_w("us_ret_clean")

        a.label("usl_show_err")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_LCD_CLEAR)
        draw_text("s_usb_err_hdr", 8, 4)
        a.mov_reg(8, 1)
        a.mov_imm4(1, 2)
        a.mov_uimm8(26, 3)
        a.mov_imm4(4, 4)
        a.bsr_abs(ADDR_LCD_TEXT)
        draw_text("s_usb_err_ok", 46, 4)
        a.bsr_lbl("flush_lcd")
        a.label("usl_err_wait")
        a.bsr_abs(ADDR_POLL_KEY)
        a.cmp_uimm8(KEY_OK, 1)
        a.beq_b("usl_err_done")
        a.cmp_uimm8(KEY_SET, 1)
        a.bne_b("usl_err_wait")
        a.label("usl_err_done")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.bsr_lbl("redraw_sew_settings")
        a.bra_w("us_ret_clean")

        # -----------------------------------------------------
        # Interactive Pattern Selector UI (R6 = 0x0001E840)
        # -----------------------------------------------------
        a.label("usb_sew_ui_loop")
        a.mov_imm32(ADDR_SEWPAT_CTRL, 6)
        a.movu_b_disp_ind(5, 6, 7)                # R7 = count
        a.movu_b_disp_ind(7, 6, 8)                # R8 = cursor
        a.cmp_reg(7, 8)
        a.blt_b("usui_cur_ok")
        a.mov_imm4(0, 8)
        a.mov_b_to_disp_ind(8, 7, 6)
        a.label("usui_cur_ok")
        # R9 = dir = ADDR_SEWPAT_BANK + 16 + cursor * 24
        a.mov_reg(8, 1)
        a.mov_uimm8(24, 14)
        a.mul_reg(14, 1)
        a.mov_imm32(ADDR_SEWPAT_BANK + 16, 9)
        a.add_reg(1, 9)

        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_LCD_CLEAR)
        a.add_simm8_sp(-32)

        # y=2: "USB PATTERNS X/Y"
        a.mov_reg(0, 14)
        emit_lit_str("USB PATTERNS ")
        a.mov_reg(8, 1)
        a.add_imm4(1, 1)
        a.bsr_lbl("us_emit_dec")
        emit_lit_str("/")
        a.mov_reg(7, 1)
        a.bsr_lbl("us_emit_dec")
        emit_buf_draw(2, 4)

        # y=15: pattern name (R9[0..11])
        a.mov_reg(9, 1)
        a.mov_imm4(1, 2)
        a.mov_uimm8(15, 3)
        a.mov_imm4(4, 4)
        a.bsr_abs(ADDR_LCD_TEXT)

        # y=27: "N:nnn W:x.x RPT/SGL"
        a.mov_reg(0, 14)
        emit_lit_str("N:")
        a.movu_w_disp_ind(16, 9, 1)               # stitch_count
        a.bsr_lbl("us_emit_dec")
        emit_lit_str(" W:")
        # Total max bight width at W_max = max_abs * 2 * 0.125 mm = max_abs / 4 mm
        a.movu_b_disp_ind(18, 9, 1)
        a.mov_uimm8(25, 2)
        a.mul_reg(2, 1)                           # max_abs * 25 (in hundredths of mm; e.g. 28->700)
        a.mov_uimm8(10, 2)
        a.divu_reg(2, 1)                          # tenths of mm (e.g. 70 for 7.0mm)
        a.mov_uimm8(10, 3)
        a.mov_reg(1, 2)
        a.divu_reg(3, 2)                          # R2 = whole mm
        a.mov_reg(2, 4)
        a.mul_reg(3, 4)
        a.sub_reg(4, 1)                           # R1 = fractional tenth (0..9)
        a.mov_reg(1, 5)                           # save frac
        a.mov_reg(2, 1)
        a.bsr_lbl("us_emit_dec")
        emit_lit_str(".")
        a.mov_reg(5, 1)
        a.bsr_lbl("us_emit_dec")
        a.movu_b_disp_ind(22, 9, 1)
        a.and_simm8(1, 1)
        a.cmp_uimm8(0, 1)
        a.bne_b("usui_lbl_sgl")
        emit_lit_str(" RPT")
        a.bra_b("usui_draw_l27")
        a.label("usui_lbl_sgl")
        emit_lit_str(" SGL")
        a.label("usui_draw_l27")
        emit_buf_draw(27, 4)

        a.add_simm8_sp(32)
        draw_text("s_usb_ui1", 40, 4)
        draw_text("s_usb_ui2", 52, 4)
        a.bsr_lbl("flush_lcd")

        # Poll key
        a.label("usui_wait")
        a.bsr_abs(ADDR_POLL_KEY)
        a.cmp_uimm8(0, 1)
        a.beq_b("usui_wait")
        a.cmp_uimm8(KEY_UP, 1)
        a.beq_b("usui_prev")
        a.cmp_uimm8(KEY_LEFT, 1)
        a.beq_b("usui_prev")
        a.cmp_uimm8(KEY_DOWN, 1)
        a.beq_b("usui_next")
        a.cmp_uimm8(KEY_RIGHT, 1)
        a.beq_b("usui_next")
        a.cmp_uimm8(KEY_ALT, 1)
        a.beq_w("usui_reload")
        a.cmp_uimm8(KEY_SET, 1)
        a.beq_w("usl_cancel_exit")
        a.cmp_uimm8(KEY_OK, 1)
        a.beq_w("usui_activate")
        a.bra_b("usui_wait")

        a.label("usui_prev")
        a.cmp_uimm8(0, 8)
        a.bne_b("usui_prev_dec")
        a.mov_reg(7, 8)
        a.label("usui_prev_dec")
        a.sub_imm4(1, 8)
        a.mov_b_to_disp_ind(8, 7, 6)
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.bra_w("usb_sew_ui_loop")

        a.label("usui_next")
        a.add_imm4(1, 8)
        a.cmp_reg(7, 8)
        a.blt_b("usui_next_set")
        a.mov_imm4(0, 8)
        a.label("usui_next_set")
        a.mov_b_to_disp_ind(8, 7, 6)
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.bra_w("usb_sew_ui_loop")

        a.label("usui_reload")
        a.bsr_lbl("usb_sew_gate_idle")
        a.cmp_uimm8(1, 1)
        a.beq_b("usui_reload_go")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.bra_b("usui_wait")
        a.label("usui_reload_go")
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.bra_w("usb_sew_load_from_usb")

        # Activate selected pattern on slot #150 (ID 182)
        a.label("usui_activate")
        a.bsr_lbl("usb_sew_gate_idle")
        a.cmp_uimm8(1, 1)
        a.beq_b("usui_act_idle_ok")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.bra_w("usui_wait")

        a.label("usui_act_idle_ok")
        a.movu_b_disp_ind(18, 9, 10)              # R10 = max_abs_bight_steps (0..28)
        a.mov_imm32(ADDR_SEW_FLAGS_1EDA, 14)
        a.movu_b_ind(14, 11)                      # R11 = DAT_00001eda

        # Straight-Stitch Plate guard (DAT_00001eda & 4 != 0)
        a.mov_reg(11, 1)
        a.and_simm8(4, 1)
        a.cmp_uimm8(0, 1)
        a.beq_b("usui_chk_twin")
        a.cmp_uimm8(0, 10)
        a.beq_b("usui_chk_twin")
        a.mov_imm4(6, 14)
        a.mov_b_to_disp_ind(14, 11, 6)            # last_err = 6
        a.mov_label32("s_usb_err_sp", 12)
        a.bra_w("usui_plate_block")

        # Width-aware Twin Needle guard (DAT_00001eda & 2 != 0)
        a.label("usui_chk_twin")
        a.mov_reg(11, 1)
        a.and_simm8(2, 1)
        a.cmp_uimm8(0, 1)
        a.beq_w("usui_plate_ok")
        a.mov_imm32(ADDR_SEW_TWIN_IDX, 14)
        a.movu_b_ind(14, 1)
        a.cmp_uimm8(5, 1)
        a.ble_b("usui_tn_idx_ok")
        a.mov_imm4(5, 1)
        a.label("usui_tn_idx_ok")
        a.mov_imm32(ADDR_SEW_TWIN_TBL, 14)
        a.add_reg(1, 14)
        a.movu_b_ind(14, 1)                       # DAT_0001c6c4[idx]
        a.mov_uimm8(28, 2)
        a.mul_reg(2, 1)
        a.mov_uimm8(70, 2)
        a.divu_reg(2, 1)                          # max_safe = (lim * 28) // 70
        a.cmp_reg(1, 10)                          # max_abs > max_safe?
        a.ble_w("usui_plate_ok")
        a.mov_imm4(6, 14)
        a.mov_b_to_disp_ind(14, 11, 6)
        a.mov_label32("s_usb_err_tn", 12)

        a.label("usui_plate_block")
        a.bsr_abs(ADDR_BEEP_ERROR)
        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_LCD_CLEAR)
        draw_text("s_usb_err_hdr", 8, 4)
        a.mov_reg(12, 1)
        a.mov_imm4(1, 2)
        a.mov_uimm8(26, 3)
        a.mov_imm4(4, 4)
        a.bsr_abs(ADDR_LCD_TEXT)
        draw_text("s_usb_err_ok", 46, 4)
        a.bsr_lbl("flush_lcd")
        a.label("usui_pb_wait")
        a.bsr_abs(ADDR_POLL_KEY)
        a.cmp_uimm8(0, 1)
        a.beq_b("usui_pb_wait")
        a.bra_w("usb_sew_ui_loop")

        a.label("usui_plate_ok")
        # Commit metadata & write SRAM rec_ptr -> DAT_0001c74c[182] (0x0001CA24)
        a.mov_b_to_disp_ind(8, 6, 6)              # +6 active_idx = cursor
        a.movu_b_disp_ind(20, 9, 1)
        a.mov_b_to_disp_ind(1, 8, 6)              # +8 active_slew_bight
        a.movu_b_disp_ind(21, 9, 1)
        a.mov_b_to_disp_ind(1, 9, 6)              # +9 active_slew_feed
        a.mov_b_to_disp_ind(10, 10, 6)            # +10 active_max_abs_bight
        a.movu_w_disp_ind(12, 9, 1)               # data_offset
        a.mov_imm32(ADDR_SEWPAT_BANK, 14)
        a.add_reg(14, 1)                          # rec_ptr in High SRAM
        a.mov_imm32(ADDR_STITCH_PTR_150, 14)
        a.mov_l_to_ind(1, 14)

        a.mov_imm4(1, 1)
        a.bsr_abs(ADDR_BEEP_CLICK)
        a.mov_uimm8(SEW_CUSTOM_SLOT_NUM, 1)
        a.bsr_abs(ADDR_SEW_STITCH_LOAD)           # svc_ffe764b1(150) -> loads SRAM pattern + slew!
        a.mov_imm32(ADDR_OP_MODE, 14)
        a.movu_b_ind(14, 1)
        a.cmp_uimm8(4, 1)
        a.bne_b("us_ret_clean")
        a.bsr_abs(ADDR_SEW_EXIT_SET)              # sys_fs_ffe9511a() -> restores Mode 1/2 & draws main screen!

        a.label("us_ret_clean")
        a.popm(6, 13)
        a.rts()

        # Helper: us_emit_dec(val=R1) -> writes unsigned 1..3 digit decimal at [R14++], clobbers R1..R4
        a.label("us_emit_dec")
        a.mov_uimm8(100, 2)
        a.mov_reg(1, 3)
        a.divu_reg(2, 3)                          # R3 = hundreds
        a.cmp_uimm8(0, 3)
        a.beq_b("ued_tens")
        a.mov_reg(3, 4)
        a.mul_reg(2, 4)
        a.sub_reg(4, 1)                           # R1 %= 100
        a.mov_uimm8(ord("0"), 4)
        a.add_reg(4, 3)
        a.mov_b_to_ind(3, 14)
        a.add_imm4(1, 14)
        a.mov_uimm8(10, 2)
        a.mov_reg(1, 3)
        a.divu_reg(2, 3)                          # force tens digit when hundreds emitted
        a.bra_b("ued_emit_t")
        a.label("ued_tens")
        a.mov_uimm8(10, 2)
        a.mov_reg(1, 3)
        a.divu_reg(2, 3)
        a.cmp_uimm8(0, 3)
        a.beq_b("ued_ones")
        a.label("ued_emit_t")
        a.mov_reg(3, 4)
        a.mul_reg(2, 4)
        a.sub_reg(4, 1)
        a.mov_uimm8(ord("0"), 4)
        a.add_reg(4, 3)
        a.mov_b_to_ind(3, 14)
        a.add_imm4(1, 14)
        a.label("ued_ones")
        a.mov_uimm8(ord("0"), 4)
        a.add_reg(4, 1)
        a.mov_b_to_ind(1, 14)
        a.add_imm4(1, 14)
        a.rts()

    # =========================================================
    # Read-only ASCII strings (<= 21 chars each for 128px LCD)
    # =========================================================
    a.cstr("s_title",   "RE-HOME & RESUME")
    a.cstr("s_l1",      "1.Remove hoop")
    a.cstr("s_l2",      " (keep fabric in!)")
    a.cstr("s_l3",      "2.Raise needle/foot")
    a.cstr("s_l4",      "OK=Home  SET=Cancel")
    a.cstr("s_home1",   "HOMING CARRIAGE...")
    a.cstr("s_home2",   "Please wait...")
    a.cstr("s_err_xy",  "XY HOMING ERROR")
    a.cstr("s_err_bnd", "BOUNDS HOME ERROR")
    a.cstr("s_err_1",   "Carriage not homed!")
    a.cstr("s_err_2",   "Start/Move locked.")
    a.cstr("s_err_3",   "OK=Exit (Re-Home)")
    a.cstr("s_err_frm", "FRAME SENSOR ERROR")
    a.cstr("s_frm_1",   "Check hoop/clear.")
    a.cstr("s_frm_2",   "OK=Retry")
    a.cstr("s_frm_3",   "SET=Abort (Locked)")
    a.cstr("s_done1",   "RE-HOME COMPLETE!")
    a.cstr("s_done2",   "Re-attach hoop now.")
    a.cstr("s_done_rw", "OK=Go  -/+=Rewind")
    a.cstr("s_nodsgn1", "No design loaded.")
    a.cstr("s_nodsgn2", "Press OK to exit.")
    a.cstr("s_nud_hdr", "MICRO-NUDGE (0.1mm)")
    a.cstr("s_nud_1",   "Arrows=0.1mm")
    a.cstr("s_nud_2",   "OK=Resume SET=Undo")
    if enable_corner_pause:
        a.cstr("s_cp_hdr",  "CORNER PAUSE")
        a.cstr("s_cp_tl",   "1/5: TOP-LEFT")
        a.cstr("s_cp_tr",   "2/5: TOP-RIGHT")
        a.cstr("s_cp_br",   "3/5: BOT-RIGHT")
        a.cstr("s_cp_bl",   "4/5: BOT-LEFT")
        a.cstr("s_cp_ctr",  "5/5: CENTER")
        a.cstr("s_cp_ndl",  "Needle UP -> step")
        a.cstr("s_cp_nav",  "OK=Next  SET=Exit")
    if enable_diag_overlay:
        a.cstr("s_dg_p1",   "DIAG 1/3 LIVE")
        a.cstr("s_dg_p2",   "DIAG 2/3 CRIT FAULT")
        a.cstr("s_dg_p3",   "DIAG 3/3 LAST POPUP")
        a.cstr("s_dg_ncrit","NO CRIT FAULT")
        a.cstr("s_dg_nlast","NO POPUP LATCHED")
        a.cstr("s_dg_nav",  "OK=Page   SET=Exit")
    if enable_usb_sew_patterns:
        a.cstr("s_usb_load1",   "LOADING SEWMOD.BIN")
        a.cstr("s_usb_load2",   "Insert USB  SET=Quit")
        a.cstr("s_usb_err_hdr", "USB PATTERN ERROR")
        a.cstr("s_usb_err_no",  "NO USB / SEWMOD.BIN")
        a.cstr("s_usb_err_rd",  "USB READ FAILED")
        a.cstr("s_usb_err_big", "FILE > 6032 BYTES")
        a.cstr("s_usb_err_crc", "BAD CRC32 CHECKSUM")
        a.cstr("s_usb_err_sz",  "SIZE MISMATCH")
        a.cstr("s_usb_err_bad", "INVALID SEWMOD.BIN")
        a.cstr("s_usb_err_sp",  "STRAIGHT PLATE! !=0")
        a.cstr("s_usb_err_tn",  "TWIN NEEDLE LIMIT!")
        a.cstr("s_usb_err_ok",  "OK/SET = Back")
        a.cstr("s_usb_ui1",     "U/D=Sel OK=Load #150")
        a.cstr("s_usb_ui2",     "alt=USB  SET=Exit")
        a.align(2)
        a.label("wpath_sewmod")
        a.emit("0:/SEWMOD.BIN\x00".encode("utf-16-le"))

    raw = a.finalize()
    gate_addrs = {stock_handler: a.labels[lbl] for stock_handler, lbl in unique_targets.items()}
    gate_addrs[ADDR_STOCK_K19_SET] = a.labels["k19_set_safe_gate"]
    planb_addrs = {}
    if tiein_stitches > 0:
        planb_addrs["tiein_arm_hook"] = a.labels["tiein_arm_hook"]
        planb_addrs["tiein_clamp_hook"] = a.labels["tiein_clamp_hook"]
    extra_addrs = {
        "corner_pause": cp_entry_addr,
        "diag_emb": diag_emb_addr,
        "diag_sew": diag_sew_addr,
        "diag_fault_hook": diag_fault_addr,
        "fast_reverse_hook": fast_rev_addr,
        "usb_sew_enter": usb_sew_enter_addr,
        "usb_sew_load_hook": usb_sew_load_hook_addr,
        "usb_sew_slew_hook": usb_sew_slew_hook_addr,
    }
    return raw, gate_addrs, planb_addrs, extra_addrs


def assert_eq(label, actual, expected):
    if actual != expected:
        raise RuntimeError(f"Stock mismatch at {label}: got {actual!r}, expected {expected!r}")


def build_firmware(args) -> int:
    in_lof = args.stock
    if not os.path.isfile(in_lof):
        raise ValueError(
            f"Stock firmware not found: {in_lof}\n"
            "Supply your own OP314057A.lof via --stock or place it in firmware/OP314057A.lof."
        )
    with open(in_lof, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    if digest != STOCK_SHA256:
        raise ValueError(
            f"Unexpected stock firmware (sha256 {digest}).\n"
            "This patch is only for OP314057A v00057 (2021-11-15)."
        )
    tmpl = lof_tool.parse_lof(in_lof)
    rom_data = bytes(tmpl["data"])
    data = bytearray(rom_data)

    preset_cfg = PRESETS[args.preset]
    f_start = preset_cfg["f_start"] if args.f_start is None else args.f_start
    f_max = preset_cfg["f_max"] if args.f_max is None else args.f_max
    ramp_power = args.ramp_power
    matched_preset = find_matching_preset(f_start, f_max, ramp_power)

    ramp, mod_hold, mod_start = generate_const_accel_table_a(f_start, f_max, power=ramp_power)
    m_info = validate_table_a_dynamics(ramp, mod_start, mod_hold, args.allow_unsafe_tiers)

    if args.motor_tiers is not None:
        try:
            tiers = [int(x.strip()) for x in args.motor_tiers.split(",") if x.strip() != ""]
        except ValueError as exc:
            raise ValueError(f"Invalid --motor-tiers list: {args.motor_tiers!r}") from exc
    elif matched_preset is not None:
        tiers = list(PRESETS[matched_preset]["motor_tiers"])
    else:
        rec = recommend_motor_tiers(ramp, mod_start, mod_hold, rom_data)
        print(
            f"ERROR: Custom Table A ({f_start:.1f} -> {f_max:.1f} Hz, p={ramp_power:.2f}) does not match a calibrated preset "
            f"(2965 Hz or 2600 Hz @ p=1.25), and --motor-tiers was omitted.\n"
            f"Softening Table A slows continuous 4.5-12.7 mm stitches; leaving stock/uncalibrated tiers in\n"
            f"0xFFE49A2F..3A risks needle-up clearance overrun!\n"
            f"Suggested PID-calibrated --motor-tiers (keep idx[6..11] stock & literals 8,11,20):\n"
            f"  --motor-tiers {','.join(str(x) for x in rec)}",
            file=sys.stderr,
        )
        return 2

    safety, idx0_info = validate_motor_tiers(tiers, ramp, mod_start, mod_hold, rom_data, args.allow_unsafe_tiers)

    if args.compare:
        custom = None
        if matched_preset is None or args.motor_tiers is not None:
            tag = f"Custom {int(round(f_max))}p{ramp_power:.2f}"
            custom = (tag, ramp, mod_start, mod_hold, tiers)
        print_comparison(rom_data, custom)

    if not (0 <= args.rewind_stitches <= 10):
        raise ValueError(f"--rewind-stitches must be 0..10, got {args.rewind_stitches}")
    if not (args.tiein_stitches == 0 or 5 <= args.tiein_stitches <= 10):
        raise ValueError(f"--tiein-stitches must be 0 (disable) or 5..10, got {args.tiein_stitches}")
    if args.tiein_stitches > 0 and args.tiein_tier not in tiers:
        raise ValueError(
            f"--tiein-tier {args.tiein_tier} is not present in active motor_tiers {tiers}!"
        )

    # Determine distinct output paths per preset / frequency configuration
    if math.isclose(f_start, 820.0, abs_tol=1e-6):
        stem = f"OP314057A_SmoothJump_ReHome_{int(round(f_max))}"
    else:
        stem = f"OP314057A_SmoothJump_ReHome_{int(round(f_start))}_{int(round(f_max))}"
    out_bin = args.out_bin or os.path.join(args.out_dir, f"{stem}.bin")
    out_lof = args.out_lof or os.path.join(args.out_dir, f"{stem}.lof")

    # --- 1. Verify exact stock bytes & apply Constant-Acceleration Table A + Motor Tiers ---
    x_max, x_hold = struct.unpack_from("<HH", data, 0xFFE5FEFC - FLASH_BASE)
    (x_start,) = struct.unpack_from("<I", data, 0xFFE5FF00 - FLASH_BASE)
    x_ramp = list(struct.unpack_from("<14H", data, 0xFFE5FF04 - FLASH_BASE))
    assert_eq("X max_idx", x_max, 13)
    assert_eq("X hold", x_hold, STOCK_HOLD)
    assert_eq("X start", x_start, STOCK_START)
    assert_eq("X Table A", x_ramp, STOCK_TABLE_A)

    struct.pack_into("<H", data, 0xFFE5FEFE - FLASH_BASE, mod_hold)
    struct.pack_into("<I", data, 0xFFE5FF00 - FLASH_BASE, mod_start)
    struct.pack_into("<14H", data, 0xFFE5FF04 - FLASH_BASE, *ramp)

    y_max, y_hold = struct.unpack_from("<HH", data, 0xFFE5FFDC - FLASH_BASE)
    (y_start,) = struct.unpack_from("<I", data, 0xFFE5FFE0 - FLASH_BASE)
    y_ramp = list(struct.unpack_from("<14I", data, 0xFFE5FFE4 - FLASH_BASE))
    assert_eq("Y max_idx", y_max, 13)
    assert_eq("Y hold", y_hold, STOCK_HOLD)
    assert_eq("Y start", y_start, STOCK_START)
    assert_eq("Y Table A", y_ramp, STOCK_TABLE_A)

    struct.pack_into("<H", data, 0xFFE5FFDE - FLASH_BASE, mod_hold)
    struct.pack_into("<I", data, 0xFFE5FFE0 - FLASH_BASE, mod_start)
    struct.pack_into("<14I", data, 0xFFE5FFE4 - FLASH_BASE, *ramp)

    m_off = 0xFFE49A2F - FLASH_BASE
    assert_eq("Motor tiers", bytes(data[m_off : m_off + 12]), STOCK_MOTOR_TIERS)
    data[m_off : m_off + 12] = bytes(tiers)

    lut_off = ADDR_PEDAL_LUT - FLASH_BASE
    assert_eq("Pedal LUT", bytes(data[lut_off : lut_off + 64]), STOCK_PEDAL_LUT)
    pedal_lut = generate_pedal_lut(args.pedal_lut)
    if args.pedal_lut != "stock":
        data[lut_off : lut_off + 64] = pedal_lut

    diag_overlay = args.diag_overlay
    diag_fault_hook = args.diag_fault_hook if args.diag_fault_hook is not None else diag_overlay
    if diag_fault_hook and not diag_overlay:
        raise ValueError("--diag-fault-hook cannot be enabled when --no-diag-overlay is set!")

    # --- 2. Inject Unified Overlay at 0xFFF90000+ & Hooks ---
    overlay, gate_addrs, planb_addrs, extra_addrs = build_overlay(
        args.rewind_stitches,
        args.tiein_stitches,
        args.tiein_tier,
        enable_corner_pause=args.corner_pause,
        enable_diag_overlay=diag_overlay,
        enable_diag_fault_hook=diag_fault_hook,
        enable_fast_reverse=(args.reverse_debounce == "fast_reverse"),
        enable_usb_sew_patterns=args.usb_sew_patterns,
    )
    ov_off = ADDR_OVERLAY_BASE - FLASH_BASE
    if any(b != 0xFF for b in data[ov_off : ov_off + len(overlay)]):
        raise RuntimeError(f"Target overlay area at {hex(ADDR_OVERLAY_BASE)} is not blank 0xFF!")
    if ADDR_OVERLAY_BASE + len(overlay) > lof_tool.BOOTLOADER_START:
        raise RuntimeError("Overlay exceeds application flash end!")
    data[ov_off : ov_off + len(overlay)] = overlay

    hook_addr = ADDR_KEYTBL_EMB_SET + IDX_ALT_KEY * 4
    (orig_handler,) = struct.unpack_from("<I", data, hook_addr - FLASH_BASE)
    assert_eq("Emb Settings alt. key handler", hex(orig_handler), hex(ADDR_BEEP_ERROR))
    struct.pack_into("<I", data, hook_addr - FLASH_BASE, ADDR_OVERLAY_BASE)

    extra_key_hooks = 0
    if args.corner_pause:
        cp_slot = ADDR_KEYTBL_EMB_SET + IDX_MEM_KEY * 4
        (orig_cp,) = struct.unpack_from("<I", data, cp_slot - FLASH_BASE)
        assert_eq("Emb Settings K23 Mem-> handler", hex(orig_cp), hex(ADDR_BEEP_ERROR))
        struct.pack_into("<I", data, cp_slot - FLASH_BASE, extra_addrs["corner_pause"])
        extra_key_hooks += 1

    if diag_overlay:
        emb_i_slot = ADDR_KEYTBL_EMB_SET + IDX_INFO_KEY * 4
        (orig_ei,) = struct.unpack_from("<I", data, emb_i_slot - FLASH_BASE)
        assert_eq("Emb Settings K17 i handler", hex(orig_ei), hex(ADDR_BEEP_ERROR))
        struct.pack_into("<I", data, emb_i_slot - FLASH_BASE, extra_addrs["diag_emb"])

        sew_i_slot = ADDR_KEYTBL_SEW_SET + IDX_INFO_KEY * 4
        (orig_si,) = struct.unpack_from("<I", data, sew_i_slot - FLASH_BASE)
        assert_eq("Sewing Settings K17 i handler", hex(orig_si), hex(ADDR_BEEP_ERROR))
        struct.pack_into("<I", data, sew_i_slot - FLASH_BASE, extra_addrs["diag_sew"])
        extra_key_hooks += 2

    if args.usb_sew_patterns:
        sew_mem_slot = ADDR_KEYTBL_SEW_SET + IDX_MEM_KEY * 4
        (orig_sm,) = struct.unpack_from("<I", data, sew_mem_slot - FLASH_BASE)
        assert_eq("Sewing Settings K23 Mem-> handler", hex(orig_sm), hex(ADDR_BEEP_ERROR))
        struct.pack_into("<I", data, sew_mem_slot - FLASH_BASE, extra_addrs["usb_sew_enter"])
        extra_key_hooks += 1

    for tbl_addr, _, stock_handler, desc in UNHOMED_KEY_HOOKS:
        (orig_fn,) = struct.unpack_from("<I", data, tbl_addr - FLASH_BASE)
        assert_eq(f"Unhomed gate key hook ({desc} @ {hex(tbl_addr)})", hex(orig_fn), hex(stock_handler))
        struct.pack_into("<I", data, tbl_addr - FLASH_BASE, gate_addrs[stock_handler])

    for tbl_addr, desc in K19_SET_HOOKS:
        (orig_fn,) = struct.unpack_from("<I", data, tbl_addr - FLASH_BASE)
        assert_eq(f"K19 Set safe hook ({desc} @ {hex(tbl_addr)})", hex(orig_fn), hex(ADDR_STOCK_K19_SET))
        struct.pack_into("<I", data, tbl_addr - FLASH_BASE, gate_addrs[ADDR_STOCK_K19_SET])

    planb_bytes = 0
    if args.tiein_stitches > 0:
        bb48_off = ADDR_HOOK_BB48 - FLASH_BASE
        bc25_off = ADDR_HOOK_BC25 - FLASH_BASE
        st10_off = ADDR_STITCH10_CALL - FLASH_BASE
        assert_eq("Plan B hook 0xFFE9BB48", bytes(data[bb48_off : bb48_off + 6]), STOCK_BB48_BYTES)
        assert_eq("Plan B hook 0xFFE9BC25", bytes(data[bc25_off : bc25_off + 4]), STOCK_BC25_BYTES)
        assert_eq("Plan B stitch-10 call 0xFFE9BDA9", bytes(data[st10_off : st10_off + 3]), STOCK_STITCH10_BYTES)

        h1 = RxAsm(ADDR_HOOK_BB48)
        h1.bra_abs(planb_addrs["tiein_arm_hook"])
        h1.nop()
        h1.nop()
        h1_bytes = h1.finalize()
        assert len(h1_bytes) == 6
        data[bb48_off : bb48_off + 6] = h1_bytes

        h2 = RxAsm(ADDR_HOOK_BC25)
        h2.bsr_abs(planb_addrs["tiein_clamp_hook"])
        h2_bytes = h2.finalize()
        assert len(h2_bytes) == 4
        data[bc25_off : bc25_off + 4] = h2_bytes
        planb_bytes = 10

    diag_hook_bytes = 0
    if diag_fault_hook:
        pop_off = ADDR_HOOK_POPUP - FLASH_BASE
        assert_eq("Diag fault hook 0xFFE8BCC6", bytes(data[pop_off : pop_off + 4]), STOCK_POPUP_BYTES)
        hp = RxAsm(ADDR_HOOK_POPUP)
        hp.bra_abs(extra_addrs["diag_fault_hook"])
        hp_bytes = hp.finalize()
        assert len(hp_bytes) == 4
        data[pop_off : pop_off + 4] = hp_bytes
        diag_hook_bytes = 4

    rev_hook_bytes = 0
    if args.reverse_debounce == "fast_reverse":
        ks_off = ADDR_HOOK_KEYSCAN - FLASH_BASE
        assert_eq("Fast-reverse hook 0xFFE6A12B", bytes(data[ks_off : ks_off + 6]), STOCK_KEYSCAN_BYTES)
        hk = RxAsm(ADDR_HOOK_KEYSCAN)
        hk.bra_abs(extra_addrs["fast_reverse_hook"])
        hk.nop()
        hk.nop()
        hk_bytes = hk.finalize()
        assert len(hk_bytes) == 6
        data[ks_off : ks_off + 6] = hk_bytes
        rev_hook_bytes = 6
    elif args.reverse_debounce == "global3":
        deb_off = ADDR_DEBOUNCE_IMM - FLASH_BASE
        assert_eq("Global debounce byte 0xFFE8864D", data[deb_off], STOCK_DEBOUNCE_SCANS)
        data[deb_off] = GLOBAL_FAST_SCANS
        rev_hook_bytes = 1
        print(
            "NOTICE: --reverse-debounce global3 reduces global switch debounce across ALL keys (7 -> 3 scans, ~5.6 ms). "
            "Hardware tactile switch bounce may trigger unintended multi-step presses on older panels.",
            file=sys.stderr,
        )

    stock_code_bytes = planb_bytes + diag_hook_bytes + rev_hook_bytes
    usb_sew_hook_bytes = 0
    if args.usb_sew_patterns:
        l_off = ADDR_SEW_STITCH_LOAD - FLASH_BASE
        s_off = ADDR_SEW_SLEW_CALC - FLASH_BASE
        assert_eq("USB Sew load hook 0xFFE764B1", bytes(data[l_off : l_off + 4]), STOCK_SEW_LOAD_BYTES)
        assert_eq("USB Sew slew hook 0xFFE7C71C", bytes(data[s_off : s_off + 4]), STOCK_SEW_SLEW_BYTES)
        hl = RxAsm(ADDR_SEW_STITCH_LOAD)
        hl.bra_abs(extra_addrs["usb_sew_load_hook"])
        hl_b = hl.finalize()
        assert len(hl_b) == 4
        data[l_off : l_off + 4] = hl_b

        hs = RxAsm(ADDR_SEW_SLEW_CALC)
        hs.bra_abs(extra_addrs["usb_sew_slew_hook"])
        hs_b = hs.finalize()
        assert len(hs_b) == 4
        data[s_off : s_off + 4] = hs_b
        usb_sew_hook_bytes = 8
    stock_code_bytes += usb_sew_hook_bytes

    # --- 3. Safety Check & Repack ---
    diffs = [i for i in range(len(data)) if data[i] != tmpl["data"][i]]
    bad = [FLASH_BASE + i for i in diffs if FLASH_BASE + i >= lof_tool.BOOTLOADER_START]
    if bad:
        raise RuntimeError(f"REFUSED: modified protected bootloader region {hex(bad[0])}")

    os.makedirs(os.path.dirname(os.path.abspath(out_bin)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(out_lof)), exist_ok=True)
    with open(out_bin, "wb") as f:
        f.write(data)

    present = bytearray(tmpl["present"][: lof_tool.BOOTLOADER_START - FLASH_BASE])
    for i in diffs:
        present[i] = 1

    lof_tool.write_lof(
        out_lof,
        tmpl["header"],
        tmpl["s0"],
        tmpl["s7"],
        tmpl["tail_option_lines"],
        bytes(data),
        present,
    )

    v = lof_tool.parse_lof(out_lof)
    if v["data"] != bytes(data):
        raise RuntimeError("Round-trip .lof verification failed!")

    tag = matched_preset if matched_preset else "custom"
    min_margin = min(s["margin"] for s in safety)
    print(f"SUCCESS: Built {os.path.basename(out_lof)} [{tag}: {f_start:.1f} -> {f_max:.1f} Hz shaped p={ramp_power:.2f}]!")
    print(f"  Output .lof   : {out_lof}")
    print(f"  Output .bin   : {out_bin}")
    print(f"  Table A T[0..13]: {ramp} (hold={mod_hold}, start={mod_start})")
    print(
        f"  10 mm real ISR: {m_info['dur_10mm_ms']:.2f} ms "
        f"(accel={m_info['accel_ms']:.2f} ms, decel={m_info['decel_ms']:.2f} ms, "
        f"launch df0=+{m_info['df'][0]:.1f} Hz, T2->T0={m_info['a_20']/1000.0:.1f}k/s2)"
    )
    print(f"  Motor tiers   : {tiers} (min nonlinear PID safety idx[1..5] = {min_margin:.3f}x)")
    print(
        f"  idx[0] audit  : tier={idx0_info['tier']} (< idx[1]={tiers[1]}), "
        f"floor safety @12.7mm = {idx0_info['margin_12_7']:.3f}x (unreferenced by sys_fs_ffe9a062/emb_vp3_ffe9d676)"
    )
    print(
        f"  Pedal LUT ({args.pedal_lut}): floor={pedal_lut[0]}, idx[16]={pedal_lut[16]}, "
        f"idx[32]={pedal_lut[32]}, idx[48]={pedal_lut[48]}, ceil={pedal_lut[-1]}"
    )
    if args.pedal_lut != "stock":
        for row in range(0, 64, 16):
            vals = ", ".join(f"{b:2d}" for b in pedal_lut[row : row + 16])
            print(f"    LUT[{row:2d}..{row+15:2d}]  : [{vals}]")
    total_hooks = 1 + len(UNHOMED_KEY_HOOKS) + len(K19_SET_HOOKS) + extra_key_hooks
    print(f"  Overlay size  : {len(overlay)} bytes @ 0x{ADDR_OVERLAY_BASE:08X}..0x{ADDR_OVERLAY_BASE + len(overlay) - 1:08X}")
    print(f"  Plan A rewind : default={args.rewind_stitches} stitches (0..10 adjustable) + 0.1 mm micro-nudge (SYNC_WAIT={hex(SYNC_WAIT_MAX_ITERS)})")
    if args.tiein_stitches > 0:
        print(
            f"  Plan B tie-in : {args.tiein_stitches} stitches @ tier {args.tiein_tier} "
            f"(arm=0x{planb_addrs['tiein_arm_hook']:08X}, clamp=0x{planb_addrs['tiein_clamp_hook']:08X}, 10B ROM hooks)"
        )
    else:
        print("  Plan B tie-in : DISABLED (--tiein-stitches 0)")
    print(
        f"  Corner-Pause  : {'ENABLED @ 0x' + format(extra_addrs['corner_pause'], '08X') + ' (Emb Set K23 Mem->)' if args.corner_pause else 'DISABLED'}"
    )
    if diag_overlay:
        fh_str = f"0x{extra_addrs['diag_fault_hook']:08X} (4B @ 0xFFE8BCC6)" if diag_fault_hook else "DISABLED (0B fault hook)"
        print(
            f"  Diag Overlay  : ENABLED (Emb K17 @ 0x{extra_addrs['diag_emb']:08X}, Sew K17 @ 0x{extra_addrs['diag_sew']:08X}; fault hook={fh_str})"
        )
    else:
        print("  Diag Overlay  : DISABLED")
    print(
        f"  Reverse deb.  : {args.reverse_debounce} "
        f"({'6B isolated K41 hook @ 0x' + format(extra_addrs['fast_reverse_hook'], '08X') if args.reverse_debounce == 'fast_reverse' else ('1B global 0xFFE8864D=3' if args.reverse_debounce == 'global3' else '0B stock 7 scans')})"
    )
    if args.usb_sew_patterns:
        print(
            f"  USB Sew Pats  : ENABLED (Sew K23 @ 0x{extra_addrs['usb_sew_enter']:08X}; "
            f"load=0x{extra_addrs['usb_sew_load_hook']:08X}, slew=0x{extra_addrs['usb_sew_slew_hook']:08X}, 8B ROM hooks)"
        )
    else:
        print("  USB Sew Pats  : DISABLED (--no-usb-sew-patterns)")
    print(f"  Key hooks     : {total_hooks} total (K18 Re-Home, {len(UNHOMED_KEY_HOOKS)} gates, {len(K19_SET_HOOKS)} K19, {extra_key_hooks} Cand5/7/USB)")
    print(f"  Stock code    : {stock_code_bytes} stock instruction bytes overwritten")
    print(f"  Total diffs   : {len(diffs)} bytes")
    return 0


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Patch YOUR OWN stock OP314057A.lof (not included in this repo).")
    p.add_argument(
        "--stock",
        default=os.path.join(ROOT_DIR, "firmware", "OP314057A.lof"),
        help="Path to your own stock OP314057A.lof (default: firmware/OP314057A.lof)",
    )
    p.add_argument(
        "--out-dir",
        default=os.path.join(ROOT_DIR, "build"),
        help="Output directory when --out-lof/--out-bin are omitted (default: build/)",
    )
    p.add_argument(
        "--preset",
        choices=sorted(PRESETS.keys()),
        default="default",
        help="Calibrated Table A preset: default (2965 Hz) or conservative (2600 Hz)",
    )
    p.add_argument("--f-start", type=float, default=None, help="Override start frequency f_0 in Hz (default 820.0)")
    p.add_argument("--f-max", type=float, default=None, help="Override max frequency f_13 in Hz (default per preset)")
    p.add_argument(
        "--ramp-power",
        type=float,
        default=DEFAULT_RAMP_POWER,
        help=f"Option A frequency shaping exponent p (default {DEFAULT_RAMP_POWER}; keeps T0->T1 & T2->T0 below stock)",
    )
    p.add_argument(
        "--motor-tiers",
        type=str,
        default=None,
        help="Comma-separated 12 motor tiers for 0xFFE49A2F..3A (required if using custom frequencies)",
    )
    p.add_argument(
        "--allow-unsafe-tiers",
        action="store_true",
        help="Allow build even if nonlinear PID safety margin < 1.000 on idx[1..5] (NOT recommended)",
    )
    p.add_argument(
        "--rewind-stitches",
        type=int,
        default=DEFAULT_REWIND_CNT,
        help=f"Default Plan A auto-rewind stitch count 0..10 on Re-Home (default {DEFAULT_REWIND_CNT})",
    )
    p.add_argument(
        "--tiein-stitches",
        type=int,
        default=DEFAULT_TIEIN_CNT,
        help=f"Plan B tie-in speed cap stitch count: 0=disable or 5..10 (default {DEFAULT_TIEIN_CNT})",
    )
    p.add_argument(
        "--tiein-tier",
        type=int,
        default=DEFAULT_TIEIN_TIER,
        help=f"Plan B tie-in speed tier cap present in active motor_tiers (default {DEFAULT_TIEIN_TIER})",
    )
    p.add_argument(
        "--corner-pause",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Enable Candidate 7 Discrete Corner-Pause mode on scr=0x01 K23 Mem-> (default enabled)",
    )
    p.add_argument(
        "--diag-overlay",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Enable Candidate 5 3-page Diagnostic LCD Overlay on K17 'i' in Emb & Sewing Settings (default enabled)",
    )
    p.add_argument(
        "--diag-fault-hook",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable 4-byte 0xFFE8BCC6 caller-PC fault capture hook for Candidate 5 (default follows --diag-overlay)",
    )
    p.add_argument(
        "--pedal-lut",
        choices=["stock", "soft"],
        default="soft",
        help="Foot-pedal / speed-slider 64-byte ADC LUT curve at 0xFFE38E3C (default soft; Tier-2 safe floor)",
    )
    p.add_argument(
        "--reverse-debounce",
        choices=["stock", "fast_reverse", "global3"],
        default="stock",
        help="Reverse button latency mode: stock (default, 0B hooks, 7 scans), fast_reverse (6B isolated K41 hook, 3 scans), or global3 (opt-in 0xFFE8864D=3)",
    )
    p.add_argument(
        "--usb-sew-patterns",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Enable USB-to-RAM Custom Sewing Patterns loader (Sew Settings K23 Mem->, default enabled)",
    )
    p.add_argument(
        "--compare",
        action="store_true",
        help="Print comparison table (Stock, Prior Linear, Const-Accel 2965 Hz, Const-Accel 2600 Hz)",
    )
    p.add_argument("--out-lof", type=str, default=None, help="Override output .lof path")
    p.add_argument("--out-bin", type=str, default=None, help="Override output .bin path")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        return build_firmware(args)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
