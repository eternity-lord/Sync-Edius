"""Timeline *source* model — what SyncForge wants EDIUS to show.

This is deliberately independent of any exporter: the timeline engine produces
a :class:`TimelineDoc`, and each exporter renders it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import List, Optional


def parse_fps(text: str) -> Fraction:
    """'59.94' -> 60000/1001, '25' -> 25, '23.976' -> 24000/1001."""
    table = {
        "23.976": "24000/1001",
        "24": "24",
        "25": "25",
        "29.97": "30000/1001",
        "30": "30",
        "50": "50",
        "59.94": "60000/1001",
        "60": "60",
    }
    if text in table:
        return Fraction(table[text])
    return Fraction(text)


@dataclass
class SourceMedia:
    """A media file on disk as far as the timeline is concerned."""

    path: str
    name: str
    duration_frames: int
    fps: Fraction
    has_video: bool = True
    has_audio: bool = True
    audio_sample_rate: int = 48000
    width: int = 1920
    height: int = 1080
    size: int = 0  # file size in bytes, if known (used by the EDIUS media db)


@dataclass
class TimelineClip:
    """One clip on one track.

    ``start_frame`` is the timeline position (absolute frames from 00:00:00:00).
    ``in_frame`` is the source in-point, ``duration`` the number of frames.
    """

    media: SourceMedia
    start_frame: int
    in_frame: int = 0
    duration: int = 0
    audio_only: bool = False
    muted: bool = False
    label: Optional[str] = None
    link_id: Optional[int] = None

    def end_frame(self) -> int:
        return self.start_frame + self.duration


@dataclass
class TimelineTrack:
    name: str
    kind: str  # "video" | "audio"
    clips: List[TimelineClip] = field(default_factory=list)
    color: Optional[str] = None

    def sort(self) -> None:
        self.clips.sort(key=lambda c: c.start_frame)


@dataclass
class TimelineDoc:
    name: str = "SyncForge"
    fps: Fraction = Fraction(25)
    sample_rate: int = 48000
    width: int = 1920
    height: int = 1080
    tracks: List[TimelineTrack] = field(default_factory=list)

    def add_track(self, name: str, kind: str, color: Optional[str] = None) -> TimelineTrack:
        t = TimelineTrack(name=name, kind=kind, color=color)
        self.tracks.append(t)
        return t

    def duration_frames(self) -> int:
        end = 0
        for t in self.tracks:
            for c in t.clips:
                end = max(end, c.end_frame())
        return end

    def validate(self) -> List[str]:
        """Return a list of human-readable problems (empty == ok)."""
        problems = []
        names = set()
        for t in self.tracks:
            if t.name in names:
                problems.append(f"duplicate track name {t.name!r}")
            names.add(t.name)
            prev_end = -1
            for c in sorted(t.clips, key=lambda c: c.start_frame):
                if c.start_frame < 0:
                    problems.append(f"{t.name}/{c.media.name}: negative start")
                if c.duration <= 0:
                    problems.append(f"{t.name}/{c.media.name}: zero duration")
                if c.in_frame < 0:
                    problems.append(f"{t.name}/{c.media.name}: negative in-point")
                if c.in_frame + c.duration > c.media.duration_frames and c.media.duration_frames:
                    problems.append(
                        f"{t.name}/{c.media.name}: out-point beyond media "
                        f"({c.in_frame + c.duration} > {c.media.duration_frames})"
                    )
                if c.start_frame < prev_end:
                    problems.append(
                        f"{t.name}: overlap at frame {c.start_frame} "
                        f"(previous clip ends {prev_end})"
                    )
                prev_end = max(prev_end, c.end_frame())
                if t.kind == "video" and c.audio_only:
                    problems.append(f"{t.name}/{c.media.name}: audio-only clip on a video track")
        return problems


# ---------------------------------------------------------------------------
# timecode helpers (drop-frame aware)


def frames_to_timecode(frames: int, fps: Fraction, drop_frame: bool = False) -> str:
    """SMPTE timecode string HH:MM:SS:FF (or ;FF when drop-frame)."""
    nom = fps.numerator
    den = fps.denominator
    fps_int = round(nom / den)
    if drop_frame and fps_int in (30, 60):
        # SMPTE 12M drop-frame: 2 labels dropped per minute at 29.97, 4 at 59.94,
        # except every tenth minute.  ``ten_min`` is the frame count of a
        # ten-minute block (17982 / 35964), ``fpm`` the count of a normal minute
        # (1798 / 3596) -- *after* the dropped labels.
        drop = 2 if fps_int == 30 else 4
        frames = int(frames)
        # a normal minute is 1798/3596 frames once the labels are dropped, a
        # ten-minute block is 17982/35964
        fpm = fps_int * 60 - drop
        ten_min = fps_int * 60 * 10 - 9 * drop
        d = frames // ten_min
        m = frames % ten_min
        total = frames + drop * 9 * d
        if m >= drop:
            total += drop * ((m - drop) // fpm)
        ff = total % fps_int
        ss = (total // fps_int) % 60
        mm = (total // (fps_int * 60)) % 60
        hh = (total // (fps_int * 3600)) % 24
        return f"{hh:02d}:{mm:02d}:{ss:02d};{ff:02d}"
    ff = frames % fps_int
    total_seconds = frames // fps_int
    ss = total_seconds % 60
    mm = (total_seconds // 60) % 60
    hh = (total_seconds // 3600) % 24
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def timecode_to_frames(tc: str, fps: Fraction, drop_frame: bool = False) -> int:
    sep = ";" if ";" in tc else ":"
    parts = tc.replace(";", ":").split(":")
    if len(parts) != 4:
        raise ValueError(f"bad timecode {tc!r}")
    hh, mm, ss, ff = (int(p) for p in parts)
    nom = fps.numerator
    den = fps.denominator
    fps_int = round(nom / den)
    if drop_frame and fps_int in (30, 60):
        drop = 2 if fps_int == 30 else 4
        total_minutes = hh * 60 + mm
        frames = ((hh * 3600 + mm * 60 + ss) * fps_int + ff) - drop * (total_minutes - total_minutes // 10)
        return frames
    return ((hh * 3600 + mm * 60 + ss) * fps_int) + ff


def build_selftest_doc(
    *,
    fps: Fraction = Fraction(60000, 1001),
    sample_rate: int = 48000,
    three_clips: bool = True,
) -> TimelineDoc:
    """The "export self-test" project: known offsets, no media required.

    Every number here is chosen so a human can check it by eye in EDIUS:

    * V1 clip A starts at 00:00:00:00, is 2 s long
    * V1 clip B starts at 00:00:05:00 (a **3 s gap** after A) and is 2 s long
    * V1 clip C starts at 00:00:10:00, 2 s long, on a *different* source
    * A1 carries the audio of A for 12 s, so audio and video must stay linked
      to the same source in-points
    """
    doc = TimelineDoc(name="SyncForge Self Test", fps=fps, sample_rate=sample_rate)

    def tc(text: str) -> int:
        """Human-friendly, drop-frame aware timecode -> frame index."""
        return timecode_to_frames(text, fps, drop_frame=(fps.denominator == 1001))

    media_a = SourceMedia(
        path=r"C:\SyncForgeSample\CAM_A.mp4",
        name="CAM_A.mp4",
        duration_frames=tc("00:02:00:00"),
        fps=fps,
        size=1_000_000,
    )
    media_b = SourceMedia(
        path=r"C:\SyncForgeSample\CAM_B.mp4",
        name="CAM_B.mp4",
        duration_frames=tc("00:02:00:00"),
        fps=fps,
        size=2_000_000,
    )

    v = doc.add_track("V1", "video")
    # A: 00:00:00:00 -> 00:00:02:00   (in-point 00:00:10:00 of CAM_A)
    v.clips.append(
        TimelineClip(media=media_a, start_frame=tc("00:00:00:00"), in_frame=tc("00:00:10:00"), duration=tc("00:00:02:00"))
    )
    # B: 00:00:05:00 -> 00:00:07:00   (3 s gap after A, different source)
    v.clips.append(
        TimelineClip(media=media_b, start_frame=tc("00:00:05:00"), in_frame=tc("00:00:20:00"), duration=tc("00:00:02:00"))
    )
    if three_clips:
        # C: 00:00:10:00 -> 00:00:12:00  (3 s gap after B, back to CAM_A)
        v.clips.append(
            TimelineClip(media=media_a, start_frame=tc("00:00:10:00"), in_frame=tc("00:01:00:00"), duration=tc("00:00:02:00"))
        )

    a = doc.add_track("A1", "audio")
    a.clips.append(
        TimelineClip(
            media=media_a,
            start_frame=tc("00:00:00:00"),
            in_frame=tc("00:00:10:00"),
            duration=tc("00:00:12:00"),
            audio_only=True,
        )
    )
    return doc
