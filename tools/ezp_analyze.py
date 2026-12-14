#!/usr/bin/env python3
"""Reproduce every quantitative claim in docs/EZP_FORMAT.md from the sample."""
from __future__ import annotations

import argparse
import glob
import sys
import zipfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from syncforge.formats.ezpcodec import parse  # noqa: E402

Q = 16384


def g(n, name):
    if n is None:
        return None
    for k in n.children:
        if k.name == name:
            return k


def walk(ns):
    for n in ns:
        yield n
        if n.is_container:
            yield from walk(n.children)


def u(b):
    return int.from_bytes(b, "little") if b else 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("ezp", nargs="?", default="samples/wedding.ezp")
    args = ap.parse_args(argv)

    with zipfile.ZipFile(args.ezp) as z:
        names = z.namelist()
        streams = {n: z.read(n) for n in names if n.endswith((".epj", ".ews"))}

    print(f"archive entries: {len(names)}")
    print(f"  .epj: {sum(1 for n in names if n.endswith('.epj'))}  .ews: {sum(1 for n in names if n.endswith('.ews'))}")
    print(f"  other: {[n for n in names if not n.endswith(('.epj', '.ews'))]}")

    from syncforge.formats.ezpcodec import serialise
    rt = sum(1 for b in streams.values() if serialise(parse(b)) == b)
    print(f"byte-identical round-trip: {rt}/{len(streams)}")

    # structural statistics
    widths = Counter()
    short_containers = []
    for name, data in streams.items():
        def rec(i, depth):
            tag = data[i]
            i += 1
            from syncforge.formats.ezpcodec import _read_len
            ln, i = _read_len(data, i)
            i += ln
            ls = i
            blen, i2 = _read_len(data, i)
            if tag in (0x80, 0xC0):
                widths[(tag, i2 - ls)] += 1
                if i2 - ls == 1:
                    short_containers.append((name, depth, blen))
                j = i2
                while j < i2 + blen:
                    j = rec(j, depth + 1)
                return i2 + blen
            return i2 + blen

        i = 0
        while i < len(data):
            i = rec(i, 0)
    print(f"container length-field widths: {dict(widths)}")
    print(f"  short-form containers: {len(short_containers)}")

    # clip statistics
    total = 0
    exact = 0
    trimmed = 0
    subframe = 0
    starts_nonzero = 0
    for name, data in streams.items():
        if not name.endswith(".epj"):
            continue
        roots = parse(data)
        tl = g(roots[0], "TimelineSequence")
        if tl is None:
            continue
        for n in walk([tl]):
            if n.name != "Clip":
                continue
            b = g(n, "BODY")
            if b is None:
                continue
            mp = g(b, "Video") or g(b, "Audio")
            if mp is None:
                continue
            sn = g(b, "SourceName")
            if sn is None or sn.text() == "null":
                continue
            S = u(g(mp, "Start").value)
            E = u(g(mp, "End").value)
            D = u(g(b, "Duration").value)
            total += 1
            if S:
                starts_nonzero += 1
            if S % Q or E % Q:
                subframe += 1
            if E - S == D * Q:
                exact += 1
            elif E - S < D * Q:
                trimmed += 1
    print(f"clips: {total}  with non-zero Start: {starts_nonzero}")
    print(f"  End-Start == Duration*16384 : {exact}")
    print(f"  trimmed (End-Start < ...)  : {trimmed}")
    print(f"  with sub-frame offsets     : {subframe}")

    # project settings
    roots = parse(streams[next(n for n in streams if n.endswith(".ews"))])
    ps = g(g(roots[0], "ProjectInformations"), "ProjectSettings")
    body = g(ps, "BODY")
    vi, ai = g(body, "VideoInfo"), g(body, "AudioInfo")
    fr = g(vi, "FrameRate")
    fs = g(vi, "FrameSize")
    print(
        f"project: {u(g(fr,'num').value)}/{u(g(fr,'den').value)} fps  "
        f"{u(g(fs,'w').value)}x{u(g(fs,'h').value)}  "
        f"{u(g(ai,'SamplingRate').value)} Hz  {u(g(ai,'ChannelCount').value)} ch  "
        f"{u(g(ai,'BitsPerSample').value)} bit"
    )


if __name__ == "__main__":
    main()
