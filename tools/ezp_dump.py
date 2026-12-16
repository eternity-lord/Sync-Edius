#!/usr/bin/env python3
"""Dump an EDIUS .ezp / .ews / .epj as an indented tree (read-only)."""
from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from syncforge.formats.ezpcodec import Node, parse  # noqa: E402


def dump(nodes, depth=0, max_value=80):
    pad = "  " * depth
    for n in nodes:
        if n.is_container:
            print(f"{pad}{n.kind} {n.name} [{len(n.children)}]")
            dump(n.children, depth + 1, max_value)
        else:
            if n.tag == 0x5A:
                v = n.text()
            elif n.tag == 0x00:
                v = n.guid()
            elif n.tag == 0x70:
                v = n.sint()
            elif n.tag == 0x68:
                import struct
                v = struct.unpack("<f", n.value)[0]
            else:
                v = n.value.hex()
            s = str(v)
            if len(s) > max_value:
                s = s[:max_value] + "…"
            print(f"{pad}{n.kind:6s} {n.name} = {s}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--entry", help="only dump this zip entry")
    args = ap.parse_args(argv)
    p = Path(args.path)
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            for name in z.namelist():
                if args.entry and name != args.entry:
                    continue
                print(f"\n=== {name} ===")
                if name.endswith((".epj", ".ews")):
                    dump(parse(z.read(name)))
                else:
                    print(z.read(name).decode("utf-8", "replace")[:2000])
    else:
        dump(parse(p.read_bytes()))


if __name__ == "__main__":
    main()
