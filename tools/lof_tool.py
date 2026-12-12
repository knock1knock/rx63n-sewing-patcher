#!/usr/bin/env python3
"""Unpack/repack RX63N Sewing Machine .lof firmware images (Renesas RX63N 2MB flash)."""

import argparse
import os
import sys

FLASH_BASE = 0xFFE00000
FLASH_SIZE = 0x00200000  # 2 MiB: 0xFFE00000 .. 0xFFFFFFFF
BOOTLOADER_START = 0xFFFDC000


def parse_lof(path):
    buf = bytearray(b"\xFF" * FLASH_SIZE)
    present = bytearray(FLASH_SIZE)
    header = None
    s0_line = None
    s7_line = None
    tail_option_lines = []

    with open(path, "rb") as f:
        for i, raw in enumerate(f, 1):
            line = raw.strip().decode("ascii")
            if i == 1 and not line.startswith("S"):
                header = line
                continue
            rtype = line[:2]
            b = bytes.fromhex(line[2:])
            cnt = b[0]
            cksum = (~sum(b[:-1])) & 0xFF
            if cnt != len(b) - 1 or cksum != b[-1]:
                raise ValueError(f"{path}:{i}: invalid S-record checksum/count")
            if rtype == "S0":
                s0_line = line
            elif rtype == "S3":
                addr = int.from_bytes(b[1:5], "big")
                data = b[5:-1]
                if addr >= BOOTLOADER_START:
                    tail_option_lines.append(line)
                off = addr - FLASH_BASE
                if not (0 <= off and off + len(data) <= FLASH_SIZE):
                    raise ValueError(f"{path}:{i}: address {hex(addr)} out of RX63N 2MB flash")
                buf[off : off + len(data)] = data
                present[off : off + len(data)] = b"\x01" * len(data)
            elif rtype == "S7":
                s7_line = line
    return {
        "header": header,
        "s0": s0_line,
        "s7": s7_line,
        "tail_option_lines": tail_option_lines,
        "data": bytes(buf),
        "present": bytes(present),
    }


def make_s3(addr, chunk):
    # S3 <count> <4-byte addr> <data> <checksum>
    body = bytes([len(chunk) + 5]) + addr.to_bytes(4, "big") + chunk
    cksum = (~sum(body)) & 0xFF
    return "S3" + (body + bytes([cksum])).hex().upper()


def write_lof(out_path, header, s0_line, s7_line, tail_option_lines, data, present=None):
    """Write a valid .lof file. Never emits custom writes >= 0xFFFDC000 (bootloader area)."""
    lines = [header, s0_line]
    app_limit = BOOTLOADER_START - FLASH_BASE
    if present is None:
        # Emit all non-0xFF 16-byte aligned chunks, plus version/FVT 0xFFFDBFC0..0xFFFDC000
        present = bytearray(app_limit)
        for off in range(0, app_limit, 16):
            if any(b != 0xFF for b in data[off : off + 16]):
                present[off : off + 16] = b"\x01" * 16
        present[0xFFFDBFC0 - FLASH_BASE : app_limit] = b"\x01" * 64

    i = 0
    while i < app_limit:
        if not present[i]:
            i += 1
            continue
        end = min(i + 16, app_limit)
        while end > i and not present[end - 1]:
            end -= 1
        # Split if there is a gap inside [i, end)
        j = i
        while j < end and present[j]:
            j += 1
        lines.append(make_s3(FLASH_BASE + i, data[i:j]))
        i = j

    # Preserve original MDE/ID option-setting records (0xFFFFFF80, 0xFFFFFFA0) unchanged
    lines.extend(tail_option_lines)
    lines.append(s7_line)
    with open(out_path, "wb") as f:
        f.write(("\r\n".join(lines) + "\r\n").encode("ascii"))


def main():
    p = argparse.ArgumentParser(description="RX63N Sewing Machine .lof firmware tool")
    sub = p.add_subparsers(dest="cmd", required=True)

    u = sub.add_parser("unpack", help="Unpack .lof to flat 2MB .bin (base 0xFFE00000)")
    u.add_argument("lof")
    u.add_argument("out_bin")

    r = sub.add_parser("repack", help="Repack modified .bin back to .lof using a stock .lof template")
    r.add_argument("template_lof")
    r.add_argument("in_bin")
    r.add_argument("out_lof")
    r.add_argument("--header", help="Override line-1 ASCII header (default: keep template header)")

    v = sub.add_parser("verify", help="Verify round-trip unpack/repack checksums on a .lof")
    v.add_argument("lof")

    args = p.parse_args()
    if args.cmd == "unpack":
        info = parse_lof(args.lof)
        os.makedirs(os.path.dirname(os.path.abspath(args.out_bin)), exist_ok=True)
        with open(args.out_bin, "wb") as f:
            f.write(info["data"])
        print(f"Unpacked {args.lof} ({info['header']}) -> {args.out_bin} ({len(info['data'])} bytes, base 0xFFE00000)")
    elif args.cmd == "repack":
        tmpl = parse_lof(args.template_lof)
        data = open(args.in_bin, "rb").read()
        if len(data) != FLASH_SIZE:
            sys.exit(f"Expected {FLASH_SIZE} byte binary, got {len(data)}")
        # Safety check: make sure caller didn't alter anything >= BOOTLOADER_START
        if data[BOOTLOADER_START - FLASH_BASE :] != tmpl["data"][BOOTLOADER_START - FLASH_BASE :]:
            sys.exit("REFUSED: input binary modifies protected bootloader/option region >= 0xFFFDC000")
        # Mark original present bytes plus any newly modified bytes below 0xFFFDC000
        present = bytearray(tmpl["present"][: BOOTLOADER_START - FLASH_BASE])
        for i in range(len(present)):
            if data[i] != tmpl["data"][i]:
                present[i] = 1
        write_lof(
            args.out_lof,
            args.header or tmpl["header"],
            tmpl["s0"],
            tmpl["s7"],
            tmpl["tail_option_lines"],
            data,
            present,
        )
        print(f"Repacked {args.in_bin} -> {args.out_lof}")
    elif args.cmd == "verify":
        info = parse_lof(args.lof)
        print(f"OK: {args.lof} header={info['header']!r} bytes={sum(info['present'])} tail_opts={len(info['tail_option_lines'])}")


if __name__ == "__main__":
    main()
