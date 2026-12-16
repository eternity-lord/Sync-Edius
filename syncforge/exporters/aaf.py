"""AAF (Advanced Authoring Format) export via the pure-Python ``pyaaf2`` writer.

EDIUS 9 imports AAF natively.  Unlike the `.ezp` path (which had to be
template based because parts of the format are still unknown), AAF is a
published format and ``pyaaf2`` writes full CFB/OLE2 containers from scratch,
so this exporter is generated **from first principles** and can be verified by
reading the file back with the same library.

Layout emitted
--------------
* one ``MasterMob`` per source file (video slot ``1``, audio slot ``100``);
* a top-level ``CompositionMob`` with one ``TimelineMobSlot`` per SyncForge
  track: picture slots for ``V`` tracks, sound slots for ``A`` tracks;
* each slot's ``Sequence`` is a list of ``SourceClip``s separated by
  ``Filler``s so gaps are real gaps at real positions;
* each ``SourceClip.start`` is the *source* in-point in edit units, and its
  position in the sequence is the implicit timeline position (AAF has no
  explicit "start on slot" per component: position is the concatenation of
  preceding components, which is why ``Filler`` objects are required).

Edit units are frames at the document rate for video, and *frames at the same
rate* for audio slots (AAF sound slots use ``edit_rate`` too; EDIUS interprets
audio sample offsets from the media itself).
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Dict, List

from ..timeline_model import TimelineDoc


class AafError(RuntimeError):
    pass


def _rational(fps: Fraction):
    import aaf2
    return aaf2.rational.AAFRational(fps.numerator, fps.denominator)


def export_aaf(doc: TimelineDoc, path: Path) -> Path:
    import aaf2

    problems = doc.validate()
    if problems:
        raise AafError("timeline invalid:\n  " + "\n  ".join(problems))

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    edit_rate = _rational(doc.fps)

    with aaf2.open(str(path), "w") as f:
        storage = f.content

        # --- source mobs, one per distinct media file -------------------
        source_mobs: Dict[str, object] = {}
        for track in doc.tracks:
            for clip in track.clips:
                key = clip.media.path
                if key in source_mobs:
                    continue
                mob = f.create.SourceMob()
                mob.name = clip.media.name
                length = max(int(clip.media.duration_frames), 1)

                # A SourceMob needs an EssenceDescriptor.  A CDCI (video)
                # descriptor is what a camera file resolves to; it carries
                # the frame size / rate the NLE needs to place the clip.
                desc = f.create.CDCIDescriptor()
                desc["SampleRate"].value = _rational(clip.media.fps or doc.fps)
                desc["Length"].value = length
                desc["StoredWidth"].value = int(clip.media.width)
                desc["StoredHeight"].value = int(clip.media.height)
                desc["FrameLayout"].value = "FullFrame"
                desc["ComponentWidth"].value = 8
                desc["HorizontalSubsampling"].value = 2
                desc["VideoLineMap"].value = [1, 2]
                desc["ImageAspectRatio"].value = aaf2.rational.AAFRational(16, 9)
                mob.descriptor = desc

                v_slot = mob.create_timeline_slot(edit_rate)
                v_slot.name = "V"
                v_slot.segment = f.create.SourceClip(
                    length=length, media_kind="picture"
                )
                v_slot.segment.start = 0
                v_slot.segment.length = length

                a_slot = mob.create_timeline_slot(edit_rate, slot_id=100)
                a_slot.name = "A"
                a_slot.segment = f.create.SourceClip(
                    length=length, media_kind="sound"
                )
                a_slot.segment.start = 0
                a_slot.segment.length = length

                storage.mobs.append(mob)
                source_mobs[key] = mob

        # --- composition ------------------------------------------------
        comp = f.create.CompositionMob()
        comp.name = doc.name or "SyncForge"
        comp.usage = "Usage_TopLevel"

        slot_id = 1
        for track in doc.tracks:
            slot = comp.create_timeline_slot(edit_rate, slot_id=slot_id)
            slot_id += 1
            slot.name = track.name
            kind = "picture" if track.kind == "video" else "sound"

            sequence = f.create.Sequence(media_kind=kind)
            sequence.components.value = []

            cursor = 0
            for clip in sorted(track.clips, key=lambda c: c.start_frame):
                if clip.start_frame > cursor:
                    filler = f.create.Filler(media_kind=kind)
                    filler.length = clip.start_frame - cursor
                    sequence.components.append(filler)
                src_mob = source_mobs[clip.media.path]
                src_slot_id = 1 if track.kind == "video" else 100
                src_slot = src_mob.slot_at(src_slot_id)
                sc = f.create.SourceClip(media_kind=kind)
                sc.mob = src_mob
                sc.slot = src_slot
                sc.start = int(clip.in_frame)
                sc.length = int(clip.duration)
                sequence.components.append(sc)
                cursor = clip.start_frame + clip.duration

            slot.segment = sequence

        storage.mobs.append(comp)
        f.save()

    # --- self check: read the file back and compare the timeline --------
    verify_aaf(path, doc)
    return path


def _decoded_tracks(path: Path) -> List[tuple]:
    """Read back (slot_name, media_kind, [(pos, src, start, length)]) from an AAF."""
    import aaf2

    comp = None
    with aaf2.open(str(path), "r") as f:
        for mob in f.content.mobs:
            if mob.usage == "Usage_TopLevel":
                comp = mob
                break
        if comp is None:
            raise AafError("no top-level composition mob in generated AAF")
        out = []
        for slot in comp.slots:
            pos = 0
            items = []
            segment = slot.segment
            for comp_obj in getattr(segment, "components", []):
                length = int(comp_obj.length)
                if isinstance(comp_obj, aaf2.components.Filler):
                    pos += length
                    continue
                ref = comp_obj
                mob_name = ref.mob.name if ref.mob is not None else None
                items.append((pos, mob_name, int(ref.start), length))
                pos += length
            out.append((slot.name, slot.media_kind, items))
        return out


def verify_aaf(path: Path, doc: TimelineDoc) -> None:
    """Read the written AAF back and assert the timeline survived."""
    got = _decoded_tracks(path)
    if len(got) != len(doc.tracks):
        raise AafError(f"AAF has {len(got)} slots, expected {len(doc.tracks)}")
    for (name, kind, items), track in zip(got, doc.tracks):
        expect_kind = "picture" if track.kind == "video" else "sound"
        if kind.lower() != expect_kind:
            raise AafError(f"{track.name}: media kind {kind} != {expect_kind}")
        want = [
            (c.start_frame, c.media.name, c.in_frame, c.duration)
            for c in sorted(track.clips, key=lambda c: c.start_frame)
        ]
        if len(items) != len(want):
            raise AafError(f"{track.name}: {len(items)} clips, expected {len(want)}")
        for (gpos, gname, gstart, glen), (wpos, wname, wstart, wlen) in zip(items, want):
            if (gpos, gname, gstart, glen) != (wpos, wname, wstart, wlen):
                raise AafError(
                    f"{track.name}: mismatch got {(gpos, gname, gstart, glen)} "
                    f"want {(wpos, wname, wstart, wlen)}"
                )
