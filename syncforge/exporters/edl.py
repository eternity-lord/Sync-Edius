"""EDL (CMX 3600) export — one EDL per track, plus a combined list file.

CMX 3600 is the only interchange format every EDIUS 9 install can import
without third-party plug-ins, and it is strict enough that we can validate it
in tests.

Format notes (CMX 3600 as written by EDIUS / Premiere / DaVinci):

    TITLE:   <name>
    FCM: NON-DROP FRAME | DROP FRAME
    001  AX       V     C        00:00:00:00 00:00:02:00 01:00:00:00 01:00:02:00
    002  AX       A     C        00:00:02:00 00:00:04:00 01:00:02:00 01:00:04:00
    * FROM CLIP NAME: MVI_7011.MP4

* reel name is an 8-character field; we use ``AX`` (aux source) and put the
  real path in a comment, which is what NLEs that cannot resolve ``AX`` read.
* ``C`` = cut.  No transitions are emitted.
* the fourth column is the *source* in/out, the fifth the *record* in/out.
* times are non-drop-frame by default; drop-frame uses ``;`` as the last
  separator and is only legal for 29.97/59.94.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Iterable, List

from ..timeline_model import TimelineClip, TimelineDoc, TimelineTrack, frames_to_timecode


class EdlError(RuntimeError):
    pass


def _fps_int(fps: Fraction) -> int:
    return round(fps.numerator / fps.denominator)


def _is_drop(fps: Fraction) -> bool:
    return fps.denominator == 1001 and _fps_int(fps) in (30, 60)


def _tc(frames: int, fps: Fraction) -> str:
    return frames_to_timecode(frames, fps, drop_frame=_is_drop(fps))


def _reel_name(media_name: str) -> str:
    stem = Path(media_name).stem.upper()
    clean = "".join(ch for ch in stem if ch.isalnum())
    return (clean or "AX")[:8]


def edl_for_track(track: TimelineTrack, fps: Fraction, title: str, *, start_record: int = 0) -> str:
    """One CMX 3600 document for a single track."""
    drop = _is_drop(fps)
    lines: List[str] = [f"TITLE: {title}", "FCM: " + ("DROP FRAME" if drop else "NON-DROP FRAME"), ""]
    event = 1
    kind = "V" if track.kind == "video" else "A"
    for clip in sorted(track.clips, key=lambda c: c.start_frame):
        rec_in = start_record + clip.start_frame
        rec_out = rec_in + clip.duration
        src_in = clip.in_frame
        src_out = clip.in_frame + clip.duration
        reel = _reel_name(clip.media.name)
        lines.append(
            f"{event:03d}  {reel:<8s} {kind:<5s} C        "
            f"{_tc(src_in, fps)} {_tc(src_out, fps)} {_tc(rec_in, fps)} {_tc(rec_out, fps)}"
        )
        lines.append(f"* FROM CLIP NAME: {clip.media.name}")
        lines.append(f"* SOURCE FILE: {clip.media.path}")
        if clip.muted:
            lines.append("* AUDIO MUTED")
        event += 1
    lines.append("")
    return "\n".join(lines)


def validate_edl(text: str, fps: Fraction) -> List[str]:
    """Structural validation; returns a list of problems."""
    problems: List[str] = []
    if not text.startswith("TITLE:"):
        problems.append("missing TITLE")
    if "FCM:" not in text:
        problems.append("missing FCM")
    event = 1
    for raw in text.splitlines():
        if not raw or raw.startswith("*") or raw.startswith("TITLE") or raw.startswith("FCM"):
            continue
        parts = raw.split()
        if len(parts) < 8:
            problems.append(f"line too short: {raw!r}")
            continue
        try:
            num = int(parts[0])
        except ValueError:
            problems.append(f"bad event number: {raw!r}")
            continue
        if num != event:
            problems.append(f"event numbering jumps at {raw!r}")
        event = num + 1
        if parts[3] != "C":
            problems.append(f"unsupported transition {parts[3]!r}")
        for tc in parts[4:8]:
            if tc.count(":") + tc.count(";") != 3:
                problems.append(f"bad timecode {tc!r} in {raw!r}")
    return problems


def export_edl(doc: TimelineDoc, out_dir: Path, *, prefix: str = "syncforge") -> List[Path]:
    """Write one .edl per track plus ``<prefix>_all.txt`` index."""
    problems = doc.validate()
    if problems:
        raise EdlError("timeline invalid:\n  " + "\n  ".join(problems))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    for tr in doc.tracks:
        if not tr.clips:
            continue
        text = edl_for_track(tr, doc.fps, f"{doc.name} - {tr.name}")
        bad = validate_edl(text, doc.fps)
        if bad:
            raise EdlError(f"{tr.name}: generated EDL failed self-check: {bad}")
        suffix = "v" if tr.kind == "video" else "a"
        p = out_dir / f"{prefix}_{suffix}{_safe(tr.name)}.edl"
        p.write_text(text, encoding="utf-8", newline="\n")
        written.append(p)
    index = out_dir / f"{prefix}_index.txt"
    index.write_text(
        "\n".join(
            [
                f"{doc.name}  ({doc.fps.numerator}/{doc.fps.denominator} fps, {doc.sample_rate} Hz)",
                "",
                "One EDL per track. Import each one on its own target track in EDIUS:",
                "  File > Import > EDL ...  then choose the matching track.",
                "",
                *[f"  {p.name}   ->  {t.name} ({t.kind})" for p, t in zip(written, [x for x in doc.tracks if x.clips])],
                "",
            ]
        ),
        encoding="utf-8",
    )
    written.append(index)
    return written


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)
