#!/usr/bin/env python3
"""
CLI decoder and verifier for custom USB sewing pattern banks (SEWMOD.BIN).

Cross-checks every header field, CRC32 checksum, directory invariant, native 22-byte
RX63N type-0 header, stitch bytecode record, scaled W_max excursion, repeat closure,
and wrap-around slew speed tier against tools/sew_pattern_designer/machine_limits.json.
"""

import argparse
import json
import os
import struct
import sys
import zlib

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_LIMITS_PATH = os.path.join(SCRIPT_DIR, "sew_pattern_designer", "machine_limits.json")


def scale_bight_at_wmax(b_rel: int, w_max: int) -> int:
    ratio = (w_max * 1000) // 28
    prod = b_rel * ratio
    aprod = abs(prod)
    q = aprod // 1000
    if (aprod % 1000) >= 500:
        q += 1
    return -q if prod < 0 else q


def expected_twin_mm10(max_abs: int) -> int:
    if max_abs <= 4:
        return 60
    if max_abs <= 12:
        return 40
    if max_abs <= 16:
        return 30
    if max_abs <= 18:
        return 25
    if max_abs <= 20:
        return 20
    if max_abs <= 21:
        return 16
    return 0


def verify_sewmod_bytes(data: bytes, limits: dict) -> dict:
    fmt = limits["format"]
    m = limits["mechanics"]
    valid_tens = {t["idx"] for t in limits["tension_presets"]}
    errors = []

    if len(data) < fmt["header_bytes"] or len(data) > fmt["max_bank_bytes"]:
        raise ValueError(f"File length {len(data)} B outside [16, {fmt['max_bank_bytes']}]")

    magic, version, count, flags, total_bytes, exp_crc = struct.unpack_from("<IBBHII", data, 0)
    if magic != fmt["magic_u32"]:
        errors.append(f"Invalid magic 0x{magic:08X} != 0x{fmt['magic_u32']:08X}")
    if version != fmt["version"]:
        errors.append(f"Unsupported version {version}")
    if not (1 <= count <= fmt["max_patterns"]):
        errors.append(f"Pattern count {count} outside 1..{fmt['max_patterns']}")
    if flags != 0:
        errors.append(f"Non-zero header flags 0x{flags:04X}")
    if total_bytes != len(data):
        errors.append(f"Header total_bytes={total_bytes} != file size={len(data)}")
    min_off = fmt["header_bytes"] + fmt["dir_entry_bytes"] * count
    if total_bytes < min_off:
        errors.append(f"total_bytes={total_bytes} < directory end {min_off}")

    zeroed = bytearray(data)
    zeroed[12:16] = b"\x00\x00\x00\x00"
    act_crc = zlib.crc32(zeroed) & 0xFFFFFFFF
    if act_crc != exp_crc:
        errors.append(f"CRC32 mismatch: header=0x{exp_crc:08X} != computed=0x{act_crc:08X}")

    decoded_patterns = []
    for i in range(count):
        if fmt["header_bytes"] + (i + 1) * fmt["dir_entry_bytes"] > len(data):
            break
        dir_off = fmt["header_bytes"] + i * fmt["dir_entry_bytes"]
        raw_name = data[dir_off : dir_off + 12]
        data_off, data_len, n_st, d_max_b, d_twin_mm10, d_slew_b, d_slew_f, d_flags, d_res = (
            struct.unpack_from("<HHHBBBBBB", data, dir_off + 12)
        )
        if b"\x00" not in raw_name:
            errors.append(f"[{i}] Name missing NUL terminator")
            name = raw_name.decode("ascii", errors="replace")
        else:
            nul = raw_name.index(0)
            prefix = raw_name[:nul]
            suffix = raw_name[nul:]
            if len(prefix) == 0 or any(b < 0x20 or b > 0x7E for b in prefix) or any(b != 0 for b in suffix):
                errors.append(f"[{i}] Invalid ASCII name bytes {raw_name!r}")
            name = prefix.decode("ascii", errors="replace")

        if d_res != 0 or (d_flags & 0xFC) != 0:
            errors.append(f"[{i}:{name}] Reserved dir bits set (flags=0x{d_flags:02X}, res=0x{d_res:02X})")
        if not (1 <= n_st <= fmt["max_stitches_per_pattern"]):
            errors.append(f"[{i}:{name}] Stitch count {n_st} outside 1..{fmt['max_stitches_per_pattern']}")
        if data_off < min_off or data_len != 22 + 2 * n_st or data_off + data_len > total_bytes:
            errors.append(f"[{i}:{name}] Bad slice off={data_off} len={data_len} total={total_bytes}")
            continue

        rec = data[data_off : data_off + data_len]
        if rec[0] != 0 or rec[1] != 1 or rec[2] != 2:
            errors.append(f"[{i}:{name}] Invalid prefix bytes {rec[:3].hex()}")
        (u16_def,) = struct.unpack_from(">H", rec, 3)
        da7_lo = (u16_def >> 13) & 7
        l_def = (u16_def >> 7) & 0x3F
        w_def = u16_def & 0x7F
        if da7_lo not in m["da7_lo_allowed"]:
            errors.append(f"[{i}:{name}] Unexpected da7_lo={da7_lo}")

        u24_len = (rec[5] << 16) | (rec[6] << 8) | rec[7]
        l_min = (u24_len >> 18) & 0x3F
        l_max = (u24_len >> 12) & 0x3F
        l_base = (u24_len >> 6) & 0x3F
        l_thresh = u24_len & 0x3F
        if l_base != m["l_base"] or l_thresh != m["l_thresh_fixed"] or not (l_min <= l_def <= l_max <= m["l_max_limit"]):
            errors.append(f"[{i}:{name}] Invalid length header (min={l_min}, def={l_def}, max={l_max}, base={l_base}, thresh={l_thresh})")

        if rec[8] != m["de1_fixed"]:
            errors.append(f"[{i}:{name}] de1=0x{rec[8]:02X} != 0x{m['de1_fixed']:02X}")

        (u32_wid,) = struct.unpack_from(">I", rec, 9)
        w_min = (u32_wid >> 25) & 0x7F
        w_max = (u32_wid >> 18) & 0x7F
        w_base = (u32_wid >> 11) & 0x7F
        w_step = (u32_wid >> 7) & 0x0F
        anchor = (u32_wid >> 5) & 0x03
        da9 = (u32_wid >> 1) & 0x07
        if (u32_wid & 0x11) != 0 or w_base != m["w_base"] or w_step != m["w_step"] or anchor > 2 or da9 > 3:
            errors.append(f"[{i}:{name}] Invalid width header (u32=0x{u32_wid:08X})")
        if not (w_min <= w_def <= w_max <= m["w_max_limit"]):
            errors.append(f"[{i}:{name}] Width bounds violated ({w_min} <= {w_def} <= {w_max} <= 28)")

        start_b = struct.unpack_from("<b", rec, 13)[0]
        if not (m["bight_min_steps"] <= start_b <= m["bight_max_steps"]):
            errors.append(f"[{i}:{name}] startB={start_b} out of bounds")

        (u16_df0,) = struct.unpack_from(">H", rec, 14)
        if u16_df0 != m["df0_dd9_u16_be"]:
            errors.append(f"[{i}:{name}] df0/dd9=0x{u16_df0:04X} != 0x{m['df0_dd9_u16_be']:04X}")

        b16 = rec[16]
        tens_idx = b16 >> 3
        b11_lo = b16 & 7
        if b11_lo not in (0, 2) or tens_idx not in valid_tens:
            errors.append(f"[{i}:{name}] Invalid tens/b16 byte 0x{b16:02X} (tens={tens_idx})")
        if rec[17] != m["de3_fixed"]:
            errors.append(f"[{i}:{name}] de3={rec[17]} != 1")
        (df2,) = struct.unpack_from(">H", rec, 18)
        if df2 != 2 * n_st + 2:
            errors.append(f"[{i}:{name}] df2={df2} != {2 * n_st + 2}")
        if rec[20] != 0 or rec[21] != 0:
            errors.append(f"[{i}:{name}] de4/de5 non-zero ({rec[20]}, {rec[21]})")

        if (d_flags & 1) != (da9 & 1):
            errors.append(f"[{i}:{name}] single_motif_stop flag mismatch")

        cur_b = start_b
        min_b = start_b
        max_b = start_b
        max_bj = 0
        max_fs = 0
        prev_df = 0
        pairs = []
        for k in range(n_st):
            db, df = struct.unpack_from("<bb", rec, 22 + 2 * k)
            pairs.append((db, df))
            if db == m["forbidden_db_opcode"]:
                errors.append(f"[{i}:{name}] St #{k+1}: forbidden db=-128 (0x80)")
            if not (-m["max_db_per_stitch"] <= db <= m["max_db_per_stitch"]):
                errors.append(f"[{i}:{name}] St #{k+1}: db={db} out of [-56, 56]")
            if not (m["feed_min_units"] <= df <= m["feed_max_units"]):
                errors.append(f"[{i}:{name}] St #{k+1}: df={df} out of [-50, 50]")
            cur_b += db
            if not (m["bight_min_steps"] <= cur_b <= m["bight_max_steps"]):
                errors.append(f"[{i}:{name}] St #{k+1}: curB={cur_b} outside [-28, 28]")
            min_b = min(min_b, cur_b)
            max_b = max(max_b, cur_b)
            max_bj = max(max_bj, abs(db))
            if k > 0:
                max_fs = max(max_fs, abs(df - prev_df))
            prev_df = df

        if (da9 & 1) == 0:
            if cur_b != start_b:
                errors.append(f"[{i}:{name}] Repeating motif unclosed: end curB={cur_b} != startB={start_b}")
            max_fs = max(max_fs, abs(pairs[0][1] - pairs[-1][1]))
            max_bj = max(max_bj, abs(pairs[0][0] - pairs[-1][0]))

        slew_b = min(m["slew_bight_clamp_max"], max_bj)
        slew_f = min(m["slew_feed_clamp_max"], max_fs)
        if d_slew_b != slew_b or d_slew_f != slew_f:
            errors.append(f"[{i}:{name}] Slew mismatch: dir=({d_slew_b},{d_slew_f}) != ({slew_b},{slew_f})")

        anc_ref = min_b if anchor == 1 else (max_b if anchor == 2 else 0)
        b_trace = [start_b]
        acc = start_b
        for db, _ in pairs:
            acc += db
            b_trace.append(acc)
        comp_max_abs = 0
        for bv in b_trace:
            sc = anc_ref + scale_bight_at_wmax(bv - anc_ref, w_max)
            if not (m["bight_min_steps"] <= sc <= m["bight_max_steps"]):
                errors.append(f"[{i}:{name}] Scaled W_max bight {sc} out of [-28, 28]")
            comp_max_abs = max(comp_max_abs, abs(sc))

        if d_max_b != comp_max_abs:
            errors.append(f"[{i}:{name}] dir max_abs_bight={d_max_b} != {comp_max_abs}")
        if d_twin_mm10 != expected_twin_mm10(comp_max_abs):
            errors.append(f"[{i}:{name}] dir twin_mm10={d_twin_mm10} != {expected_twin_mm10(comp_max_abs)}")
        exp_sp = 2 if comp_max_abs == 0 else 0
        if (d_flags & 2) != exp_sp:
            errors.append(f"[{i}:{name}] dir straight_plate flag mismatch")

        decoded_patterns.append({
            "index": i,
            "name": name,
            "stitches": n_st,
            "single_stop": bool(da9 & 1),
            "anchor": anchor,
            "w_range": (w_min, w_def, w_max),
            "l_range": (l_min, l_def, l_max),
            "tens_idx": tens_idx,
            "max_abs_bight": comp_max_abs,
            "max_twin_mm10": d_twin_mm10,
            "slew_bight": slew_b,
            "slew_feed": slew_f,
            "straight_plate_ok": comp_max_abs == 0,
            "pairs": pairs,
        })

    if errors:
        raise ValueError("\n".join(errors))

    return {
        "total_bytes": total_bytes,
        "crc32": act_crc,
        "pattern_count": count,
        "patterns": decoded_patterns,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Verify a SEWMOD.BIN bank against verified RX63N firmware limits")
    p.add_argument("sewmod_path", help="Path to SEWMOD.BIN file")
    p.add_argument("--limits", default=DEFAULT_LIMITS_PATH, help="Path to machine_limits.json")
    args = p.parse_args(argv)

    with open(args.limits, "r", encoding="utf-8") as f:
        limits = json.load(f)
    with open(args.sewmod_path, "rb") as f:
        data = f.read()

    try:
        res = verify_sewmod_bytes(data, limits)
    except ValueError as exc:
        print(f"VERIFY FAILED: {args.sewmod_path}\n{exc}", file=sys.stderr)
        return 1

    print(
        f"VERIFY OK: {args.sewmod_path} "
        f"({res['pattern_count']} patterns, {res['total_bytes']}/{limits['format']['max_bank_bytes']} B, "
        f"CRC32=0x{res['crc32']:08X})"
    )
    for pat in res["patterns"]:
        mode = "SINGLE-STOP" if pat["single_stop"] else "REPEAT"
        twin = f"Twin<={pat['max_twin_mm10']/10:.1f}mm" if pat["max_twin_mm10"] > 0 else "Std-7mm-only"
        sp = "StraightPlate-OK" if pat["straight_plate_ok"] else "Zigzag"
        print(
            f"  [{pat['index']:2d}] {pat['name']:<11s}  N={pat['stitches']:3d}  {mode:<11s}  "
            f"max|B|={pat['max_abs_bight']:2d} ({pat['max_abs_bight']*0.125:.3f}mm)  "
            f"slew=({pat['slew_bight']:2d},{pat['slew_feed']:3d})  {twin}  {sp}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
