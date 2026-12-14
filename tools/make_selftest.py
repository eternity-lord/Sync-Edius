#!/usr/bin/env python3
"""Write the export self-test project in all three formats.

    python tools/make_selftest.py [outdir]

Then follow docs/VERIFY_IN_EDIUS.md.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from syncforge.exporters.aaf import export_aaf  # noqa: E402
from syncforge.exporters.edl import export_edl  # noqa: E402
from syncforge.exporters.ezp import export_ezp  # noqa: E402
from syncforge.timeline_model import build_selftest_doc  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("outdir", nargs="?", default="out")
    args = ap.parse_args(argv)

    out = pathlib.Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)

    doc = build_selftest_doc()
    problems = doc.validate()
    if problems:
        print("timeline invalid:", problems, file=sys.stderr)
        return 1

    print(f"timeline: {doc.name}  {doc.fps} fps  {doc.sample_rate} Hz")
    for track in doc.tracks:
        for clip in track.clips:
            print(
                f"  {track.name:3s} {clip.media.name:12s} "
                f"start={clip.start_frame:5d} in={clip.in_frame:6d} dur={clip.duration:5d}"
            )

    epz = out / "selftest.ezp"
    report = export_ezp(doc, epz)
    print(f"\n[ok] {epz}  ({epz.stat().st_size} bytes)")
    print(f"     report: {epz}.report.txt")
    for line in report.verified:
        print(f"       [ok] {line}")
    for line in report.assumptions:
        print(f"       [!]  {line}")

    aaf = out / "selftest.aaf"
    export_aaf(doc, aaf)
    print(f"[ok] {aaf}  ({aaf.stat().st_size} bytes, read-back verified)")

    files = export_edl(doc, out / "edl")
    for f in sorted(files):
        print(f"[ok] {f}")

    print("\nNext: docs/VERIFY_IN_EDIUS.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
