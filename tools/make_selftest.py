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


def _basename(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def _normalise_media_path(path: str) -> str:
    """Make a Windows path absolute, without mangling it on a POSIX host."""
    if ":" in path[:3] or path.startswith("\\\\"):
        return path  # already a Windows absolute / UNC path
    return str(pathlib.Path(path).resolve())


def _apply_media_overrides(doc, args) -> None:
    """Point the self-test at real files on this machine.

    The built-in timeline uses placeholder paths so the export can be produced
    without any media.  For a meaningful EDIUS test you want real files, and
    the in-points (10 s, 20 s, 60 s) must fit inside them -- so the caller
    states how long their files are.
    """
    targets = {"CAM_A": (args.media_a, args.dur_a), "CAM_B": (args.media_b, args.dur_b)}
    # capture the identity BEFORE renaming anything: clip 1 is CAM_A, clip 2 is
    # CAM_B, clip 3 is CAM_A -- looking at media.name while mutating it would
    # silently mis-assign once clip 1 has been renamed.
    plan = []
    for clip in [c for t in doc.tracks for c in t.clips]:
        key = "CAM_A" if "CAM_A" in clip.media.name else "CAM_B"
        plan.append((clip, key))

    for clip, key in plan:
        path, dur = targets[key]
        if path:
            # accept both `/` and `\\` regardless of the host OS: these are
            # media paths for EDIUS on Windows, even when the export is
            # produced on another machine.
            clip.media.path = _normalise_media_path(path)
            clip.media.name = _basename(path)
        if dur:
            clip.media.duration_frames = dur
        elif path:
            print(
                f"warning: {key} length not given "
                f"(--dur-{'a' if key == 'CAM_A' else 'b'}); keeping the "
                "2-minute placeholder length",
                file=sys.stderr,
            )
    doc.name = "SyncForge Self Test"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("outdir", nargs="?", default="out")
    ap.add_argument("--media-a", help="real file to use for CAM_A (default: placeholder path)")
    ap.add_argument("--media-b", help="real file to use for CAM_B (default: placeholder path)")
    ap.add_argument(
        "--dur-a",
        type=int,
        help="length of media A in frames (default: the built-in 2-minute placeholder)",
    )
    ap.add_argument(
        "--dur-b",
        type=int,
        help="length of media B in frames (default: the built-in 2-minute placeholder)",
    )
    args = ap.parse_args(argv)

    out = pathlib.Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)

    doc = build_selftest_doc()
    if args.media_a or args.media_b or args.dur_a or args.dur_b:
        _apply_media_overrides(doc, args)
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
