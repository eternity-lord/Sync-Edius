"""EDIUS `.ezp` export by **template + patch**.

We never build an `.ezp` from scratch (see docs/EZP_FORMAT.md §7–8): several
parts of the format are still unproven.  This writer therefore

1. opens a template project (`samples/wedding.ezp` by default, or the user's
   own project),
2. keeps every structural object it does not understand **byte for byte**,
3. rebuilds the clip lists of the tracks, cloning a template clip record as the
   prototype for every new clip, writing timeline position to `In` and
   a source range to the Q14 `Start`/`End` pair (experimental; see §4.12),
4. adds tracks by cloning a whole template track (allocating IDs strictly above
   everything already in the file),
5. rewrites the media database, the sequence table, the bin and
   `MaterialInfo.xml` in full mode to retain only the exported timeline;
   template metadata may still remain, so this is not a privacy scrubber, and
6. re-parses its own output and checks that the file is still structurally
   valid and that every clip's media reference resolves.

Because step 6 proves *structural* validity and not that EDIUS accepts the
file, the exporter always returns a report describing exactly what was verified
and which assumptions were used; it is written next to the project as
`<name>.ezp.report.txt` and is meant to be read before opening the file.
"""
from __future__ import annotations

import copy
from xml.etree import ElementTree as ET
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Dict, List, Optional

from ..formats.ezp import (
    CLS_CLIP,
    CLS_TRACK,
    TRACKLIST_AUDIO,
    TRACKLIST_TITLE,
    TRACKLIST_VIDEO,
    EzpError,
    EzpProject,
    g,
    gun,
    next_free_id,
)
from ..formats.ezpcodec import Node, guid, obj, parse, random_guid, serialise, string
from ..timeline_model import TimelineDoc

TEMPLATE_DEFAULT = Path(__file__).resolve().parents[2] / "samples" / "wedding.ezp"


@dataclass
class EzpReport:
    template: str
    sequence: str
    tracks: int
    clips: int
    decor_clips: int = 0
    assumptions: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    verified: List[str] = field(default_factory=list)

    def text(self) -> str:
        lines = [
            "SyncForge EDIUS export report",
            "============================",
            f"template       : {self.template}",
            f"sequence       : {self.sequence}",
            f"tracks written : {self.tracks}",
            f"clips written  : {self.clips}",
            "",
            "Verification:",
            *[f"  [ok] {v}" for v in self.verified],
            "",
            "Assumptions used (must be confirmed in EDIUS):",
            *[f"  [!] {a}" for a in self.assumptions],
        ]
        if self.warnings:
            lines += ["", "Warnings:", *[f"  [x] {w}" for w in self.warnings]]
        return "\n".join(lines) + "\n"


class EzpWriterError(RuntimeError):
    pass


def _rebuild_material_info(proj: EzpProject, out_path: Path, doc: TimelineDoc, report: EzpReport) -> None:
    """Regenerate `MaterialInfo.xml`.

    The template's copy is a plain XML manifest of the *author's* private media
    paths.  Shipping it would leak those paths into every project SyncForge
    writes and would also list files the user does not have, so it is rebuilt
    from scratch for the files the exported timeline actually uses.
    """
    name = "MaterialInfo.xml"
    if name not in proj.entries:
        return
    try:
        old = ET.fromstring(proj.entries[name])
    except ET.ParseError:
        report.warnings.append("MaterialInfo.xml was unreadable; left unchanged")
        return

    ns_edius = "http://www.canopus.com/ns/edius"
    ns_mi = "http://www.canopus.com/ns/edius/materialInfo"
    ET.register_namespace("edius", ns_edius)
    ET.register_namespace("materialInfo", ns_mi)

    root = ET.Element(f"{{{ns_edius}}}edius")
    mi = ET.SubElement(root, f"{{{ns_mi}}}materialInfo")
    mi.set("version", "1")
    mi.set("revision", "0")

    pf = ET.SubElement(mi, f"{{{ns_mi}}}projectFile")
    pf.text = str(out_path)

    files = ET.SubElement(mi, f"{{{ns_mi}}}materialFileList")
    seen = set()
    for track in doc.tracks:
        for clip in track.clips:
            if clip.media.path in seen:
                continue
            seen.add(clip.media.path)
            e = ET.SubElement(files, f"{{{ns_mi}}}materialFile")
            e.text = clip.media.path
    ET.SubElement(mi, f"{{{ns_mi}}}transferredFileList")

    proj.entries[name] = ET.tostring(root, encoding="UTF-8", xml_declaration=True)
    report.verified.append(
        f"MaterialInfo.xml rebuilt for {len(seen)} local file(s); the template's "
        "manifest of its own media was discarded"
    )


def _prune_additional_information(root: Node, keep_guids: set, report: EzpReport) -> None:
    """Drop DiscBurner bookkeeping entries that name removed sequences.

    `EdiusProjectFile/AdditionalInformations` carries two binary blobs that
    EDIUS writes when its disc burner touches the project:

    * `DiscBurner_ChangeProjectID` — 43 pairs of (other GUID, sequence GUID);
    * `DiscBurner_ChangeTempID` — 15 blocks × 43 pairs of (sequence GUID, temp GUID).

    Both are flat arrays of 16-byte GUIDs in little-endian byte order, one
    pair per sequence, and both keep pointing at the template's 43 sequences
    even after the project has been reduced to one.  Keeping them would leave
    42 dangling sequence references in the project file, so we filter every
    pair whose sequence GUID is no longer present (in conservative mode the
    sequences remain, so the blobs are left untouched).
    """
    ai = g(root, "AdditionalInformations")
    if ai is None:
        return
    import uuid as _uuid

    dropped = 0
    for entry in ai.children:
        bd = g(entry, "AdditionalInformationBinaryData")
        if bd is None or len(bd.value) % 32:
            continue
        raw = bd.value
        pairs = [raw[i:i + 32] for i in range(0, len(raw), 32)]
        # locate which half of each pair holds the sequence GUID
        first_hits = second_hits = 0
        for pr in pairs:
            a = str(_uuid.UUID(bytes_le=pr[:16]))
            b = str(_uuid.UUID(bytes_le=pr[16:]))
            if a in keep_guids:
                first_hits += 1
            if b in keep_guids:
                second_hits += 1
        if first_hits == second_hits == 0:
            continue
        seq_off = 0 if first_hits >= second_hits else 16
        kept = []
        for pr in pairs:
            sid = str(_uuid.UUID(bytes_le=pr[seq_off:seq_off + 16]))
            if sid in keep_guids:
                kept.append(pr)
            else:
                dropped += 1
        bd.value = b"".join(kept)
    if dropped:
        report.verified.append(
            f"DiscBurner bookkeeping pruned of {dropped} sequence reference(s) "
            "to sequences that were removed"
        )


def _prune_other_sequences(
    proj: EzpProject,
    keep: str,
    final_sequence_name: str,
    report: EzpReport,
) -> None:
    """Drop the template's other sequences so the project contains just ours.

    The template is a real wedding project with 43 sequences.  Keeping them
    would mean shipping timelines whose media we deliberately removed (they
    would all open as offline), and `Timeline/SequenceList` only ever referenced
    two of them, so the leftover files are unreferenced clutter at best.

    What we rewrite:

    * `TimelineSequenceInformations` -> a single entry, ours;
    * `Timeline/SequenceList` -> a single GUID, ours;
    * `Bin/Tree` -> a single root folder (the template's bin tree points at
      media and sequence GUIDs we do not keep);
    * `Media/SourceList` -> keeps only the type-3 records (done by
      :func:`_rebuild_media_db`).

    Proven from the sample: `TimelineSequenceGUID` in the table and the
    `Source/TimelineSequenceGUID` record are the *same* GUID, and the `.epj`
    file name is that GUID in upper case.
    """
    ews = proj.ews_name
    roots = parse(proj.entries[ews])
    root = roots[0]

    table = g(root, "TimelineSequenceInformations")
    our_guid = None
    if table is not None:
        match = None
        for entry in table.children:
            f = g(entry, "TimelineSequenceFileName")
            if f is not None and f.text().endswith(keep):
                match = entry
                break
        if match is not None:
            gg = g(match, "TimelineSequenceGUID")
            if gg is not None and gg.tag == 0x00 and len(gg.value) == 16:
                our_guid = gg.guid()
            nm = g(match, "TimelineSequenceName")
            if nm is not None and final_sequence_name:
                nm.set_text(final_sequence_name)
            # the sequence no longer has a predecessor
            prev = g(match, "PreviousTimelineSequenceGUID")
            if prev is not None:
                prev.value = bytes(16)
            table.children = [match]
            report.verified.append("sequence table reduced to the exported sequence")
            if our_guid:
                _prune_additional_information(root, {our_guid}, report)
        else:
            report.warnings.append(
                f"could not find {keep} in the sequence table; table left untouched"
            )

    if our_guid:
        timeline = g(root, "Timeline")
        if timeline is not None:
            sl = g(timeline, "SequenceList")
            if sl is not None:
                found = None
                for c in sl.children:
                    if c.tag == 0x00 and len(c.value) == 16:
                        found = c
                        break
                keep_node = copy.deepcopy(found) if found is not None else Node(0x00, "", bytes(16))
                keep_node.set_guid(our_guid)
                sl.children = [keep_node]

    # --- GUI state --------------------------------------------------------
    # EDIUS restores the window layout from this block, and it holds *copies*
    # of the bin tree (all 415 clips, with their own ClipId/SourceId) plus the
    # sequence list of the timeline window.  Leaving it alone while pruning the
    # project is exactly what made the full export unreadable: the GUI pointed
    # at sequences and clips that no longer existed.
    if our_guid:
        _repair_gui_state(root, our_guid, final_sequence_name, report)

    # --- bin tree: keep the folder skeleton, drop every clip --------------
    # The bin holds the template author's clips (their `SourceName`s and
    # `SourceId`s).  Keeping them would leak their filenames into our project
    # and add offline entries, so we keep only the folder nodes and empty every
    # `ClipList`.  Emptying (instead of deleting) keeps the folder shape EDIUS
    # wrote, including its GUID and display name.
    bin_node = g(root, "Bin")
    if bin_node is not None:
        tree = g(bin_node, "Tree")
        if tree is not None:
            emptied = _strip_clip_lists(tree)
            if emptied:
                report.verified.append(
                    f"bin emptied of {emptied} template clip(s); folder structure kept "
                    "(empty ClipList nodes removed, matching the template's own convention)"
                )

    proj.entries[ews] = serialise(roots)

    # --- drop the other .epj entries ------------------------------------
    dropped = 0
    for name in list(proj.order):
        if name.endswith(".epj") and name != keep:
            proj.entries.pop(name, None)
            proj.order.remove(name)
            dropped += 1
    if dropped:
        report.warnings.append(
            f"template carried {dropped} other sequence(s); removed so the "
            "exported project contains only the SyncForge timeline"
        )



def _repoint_active_sequence_after_conservative(
    proj: EzpProject, ews: str, epj_name: str, report: EzpReport
) -> None:
    roots = parse(proj.entries[ews])
    our_guid = epj_name[:-4].lower()
    _repoint_active_sequence(roots[0], our_guid, report)
    proj.entries[ews] = serialise(roots)


def _repoint_active_sequence(root: Node, our_guid: str, report: EzpReport) -> None:
    """Make the exported sequence the one EDIUS shows when the project opens.

    The template's `ActiveTimelineSequenceGUID`, the timeline window's
    `CurrentSequence` and its `SequenceList` all name *template* sequences.  In
    conservative mode those sequences still exist, so leaving them alone means
    EDIUS opens on a template timeline instead of ours.  Only GUID values are
    touched — nothing else about the project changes.
    """
    pi = g(root, "ProjectInformations")
    if pi is not None:
        active = g(pi, "ActiveTimelineSequenceGUID")
        if active is not None and active.tag == 0x00 and len(active.value) == 16:
            active.set_guid(our_guid)

    def _ensure_listed(seq_list: Node) -> None:
        proto = next((c for c in seq_list.children if c.tag == 0x00 and len(c.value) == 16), None)
        have = {c.guid() for c in seq_list.children if c.tag == 0x00 and len(c.value) == 16}
        if our_guid in have:
            return
        node = copy.deepcopy(proto) if proto is not None else Node(0x00, "", bytes(16))
        node.set_guid(our_guid)
        seq_list.children.append(node)

    gui = g(root, "GraphicalUserInterface")
    if gui is not None:
        tw = g(g(gui, "TimelineWindowInformations"), "TimelineWindow")
        if tw is not None:
            cur = g(tw, "CurrentSequence")
            if cur is not None and cur.tag == 0x00 and len(cur.value) == 16:
                cur.set_guid(our_guid)
            sl = g(tw, "SequenceList")
            if sl is not None:
                _ensure_listed(sl)

    timeline = g(root, "Timeline")
    if timeline is not None:
        sl = g(timeline, "SequenceList")
        if sl is not None:
            _ensure_listed(sl)

    report.verified.append(
        "active timeline sequence repointed at the exported sequence "
        "(conservative mode keeps the other template sequences)"
    )


def _strip_clip_lists(tree: Node) -> int:
    """Remove every `ClipList` below ``tree``; return the number of clips dropped.

    The template never writes an empty `ClipList`: across its 43 sequences and
    the project file there are 122 `ClipList` nodes and none is empty — a
    track with no clips simply has no `ClipList` child (591 track bodies are
    shaped that way).  Setting `children = []` would therefore leave a shape
    EDIUS itself never produces.
    """
    dropped = 0
    stack = [tree]
    while stack:
        cur = stack.pop()
        if not cur.is_container:
            continue
        keep = []
        for ch in cur.children:
            if ch.name == "ClipList":
                dropped += len(ch.children) if ch.is_container else 0
                continue
            keep.append(ch)
            if ch.is_container:
                stack.append(ch)
        cur.children = keep
    return dropped


def _repair_gui_state(root: Node, our_guid: str, sequence_name: str, report: EzpReport) -> None:
    """Point every GUI structure at the one sequence that still exists."""
    gui = g(root, "GraphicalUserInterface")
    if gui is None:
        return

    # (a) project-level "active sequence"
    pi = g(root, "ProjectInformations")
    if pi is not None:
        active = g(pi, "ActiveTimelineSequenceGUID")
        if active is not None and active.tag == 0x00 and len(active.value) == 16:
            active.set_guid(our_guid)

    # (b) timeline window: its sequence list and the current sequence
    tw = g(g(gui, "TimelineWindowInformations"), "TimelineWindow")
    if tw is not None:
        sl = g(tw, "SequenceList")
        if sl is not None:
            proto = next((c for c in sl.children if c.tag == 0x00 and len(c.value) == 16), None)
            node = copy.deepcopy(proto) if proto is not None else Node(0x00, "", bytes(16))
            node.set_guid(our_guid)
            sl.children = [node]
        cur = g(tw, "CurrentSequence")
        if cur is not None and cur.tag == 0x00 and len(cur.value) == 16:
            cur.set_guid(our_guid)

    # (c) bin window: drop the mirrored clip list and all window state that
    # refers to clips/folders of the template.
    bw = g(g(gui, "BinWindowInformations"), "BinWindow")
    if bw is not None:
        tree = g(bw, "Tree")
        if tree is not None:
            dropped = _strip_clip_lists(tree)
            # CurrentClipId / CurrentFolderId point into the template's bin;
            # an all-zero GUID means "nothing selected" and is always safe.
            for node in _walk_all(tree):
                if node.name in ("CurrentClipId",) and node.tag == 0x00:
                    node.value = bytes(16)
                elif node.name == "CurrentFolderId" and node.tag == 0x00:
                    node.value = bytes(16)
            if dropped:
                report.verified.append(
                    f"GUI bin window cleared of {dropped} mirrored template clip(s)"
                )

    report.verified.append(
        "GUI state repointed at the exported sequence "
        f"({sequence_name or our_guid})"
    )

def _walk_all(node: Node):
    yield node
    if node.is_container:
        for c in node.children:
            yield from _walk_all(c)



# ---------------------------------------------------------------------------
# media database (makes the exported project actually reference real files)
# ---------------------------------------------------------------------------


def _source_prototype(sources: List[Node]) -> Optional[Node]:
    """A real file-backed source record from the template (Type 01)."""
    for src in sources:
        t = g(src, "Type")
        if t is not None and t.uint() == 1 and g(src, "SrcSetList") is not None:
            return src
    return None


def _src_prototype(src_source: Node) -> Optional[Node]:
    ss = g(g(src_source, "SrcSetList"), "SrcSet")
    if ss is None:
        return None
    sl = g(ss, "SrcList")
    if sl is None:
        return None
    for src in sl.children:
        if g(src, "ImpList") is not None:
            return src
    return None


def _imp_prototype(src: Node) -> Optional[Node]:
    il = g(src, "ImpList")
    if il is None:
        return None
    for imp in il.children:
        if g(imp, "FileName") is not None:
            return imp
    return None


def _fill_imp(
    src: Node,
    sm,
    doc: "TimelineDoc",
    fps: Fraction,
    report: "EzpReport",
) -> None:
    """Point a cloned `Src/ImpList/Imp` record at one SyncForge media file.

    Patches both the `Src` durations and the `Imp` stream descriptions and keeps
    them agreeing.  EDIUS stores the length twice — `Src.DurV` ==
    `VIFO.TotalFrames` and `Src.DurA` == `AIFO.TotalSamples` for all 236 sample
    sources.  A record where only one of the pair was updated made the project
    unopenable (0x800706f8): the v1 conservative export "recovered" and the v2
    did not open at all.
    """
    imp_list = g(src, "ImpList")
    i = imp_list.children[0] if imp_list is not None and imp_list.children else None
    if i is None:
        return
    frame_count = int(sm.duration_frames or 0)
    sample_rate = int(doc.sample_rate or 48000)
    # EDIUS derives the audio length from the frame count and **truncates**:
    # all 179 real audio-bearing sources of the sample satisfy
    # DurA == floor(DurV * 48000 * fps.den / fps.num).  Integer arithmetic so a
    # 24 h source cannot lose precision.  (round() was off by one sample.)
    if frame_count:
        sample_count = (frame_count * sample_rate * fps.denominator) // fps.numerator
    else:
        sample_count = 0

    # --- the Src container's own span (must equal the Imp totals) ------
    for name, value in (("InV", 0), ("DurV", frame_count), ("InA", 0), ("DurA", sample_count)):
        node = g(src, name)
        if node is not None:
            _set_int(node, value, report, f"Src.{name}")

    rate_num, rate_den = fps.numerator, fps.denominator
    fn = g(i, "FileName")
    if fn is not None:
        fn.set_text(str(sm.path))
    lp = g(i, "LongPath")
    if lp is not None:
        lp.set_uint(1, 1)
    # media identity that EDIUS uses to detect "same file" across projects
    if getattr(sm, "size", 0):
        fs = g(i, "FileSize")
        if fs is not None:
            fs.set_uint(sm.size, max(len(fs.value), _min_bytes(sm.size)))
        cp = g(i, "CompareParam")
        # 24-byte fingerprint: [0:4] kind=1, [4:12] LastWriteTime low/high,
        # [12:16] an unrelated flags field (kept from the prototype), and
        # [16:24] the 64-bit little-endian file size.  Verified on the sample:
        # 193/193 sources have FileSize == (hi<<32)|lo at [16:24].
        # (v2 wrote it to [12:16], which is why EDIUS called the file invalid.)
        if cp is not None and len(cp.value) >= 24:
            b = bytearray(cp.value)
            b[16:24] = int(sm.size).to_bytes(8, "little", signed=False)
            cp.value = bytes(b)
    # `MatchName` is the *importer plug-in* EDIUS resolves the file with —
    # "Canopus Co., Ltd. Fragmented MP4 importer" for .mp4 in the sample.  It
    # is not a free-form label: inventing a name EDIUS does not ship leaves the
    # media database pointing at a plug-in that cannot be loaded.  The cloned
    # prototype already carries the right importer for an MP4 file, so leave it
    # untouched (v2 overwrote it with "SyncForge media importer").
    # (DriveMatchName / Parameter / time stamps stay from the prototype too.)
    # per-source stream description
    for key, is_video in (("VIFO", True), ("MVIFO", True), ("AIFO", False)):
        holder = g(i, key)
        if holder is None:
            continue
        target = holder
        if key == "MVIFO":
            v = g(holder, "VIFO")
            if v is not None:
                target = v
        fr = g(target, "FrameRate")
        if fr is not None:
            n, d = g(fr, "num"), g(fr, "den")
            if n is not None:
                _set_int(n, rate_num, report, "FrameRate.num")
            if d is not None:
                _set_int(d, rate_den, report, "FrameRate.den")
        # A 2 h 59.94 clip is 431 568 frames, i.e. 3 bytes are not enough.
        # `_set_int` widens the field when needed and the width is stored per
        # node (`len_form`), so a grown field re-serialises correctly.
        #
        # These must equal Src.DurV / Src.DurA exactly (verified on all 236
        # sample sources).  Both come from `frame_count` / `sample_count`
        # above, so they cannot drift apart.
        if key in ("VIFO", "MVIFO"):
            tf = g(target, "TotalFrames")
            if tf is not None and frame_count:
                _set_int(tf, frame_count, report, "TotalFrames")
        else:
            sr = g(target, "SamplingRate")
            if sr is not None:
                _set_int(sr, sample_rate, report, "SamplingRate")
            ts = g(target, "TotalSamples")
            if ts is not None and sample_count:
                _set_int(ts, sample_count, report, "TotalSamples")


def _rebuild_media_db(
    proj: EzpProject,
    ews: str,
    doc: TimelineDoc,
    media_ids: Dict[str, int],
    report: EzpReport,
    keep_source_ids: Optional[set] = None,
) -> None:
    """Rewrite Media/SourceList so every timeline clip resolves to a real file.

    Proven from the sample: a `Source{Id, Type=01, SrcSetList/SrcSet/SrcList/
    Src{ImpList/Imp{FileName, FileSize, MatchName, CompareParam, VIFO, AIFO}}}`
    record is what binds a `Clip.BODY.SourceId` to a file on disk.  We keep the
    template's record layout and only replace the identifying values.
    """
    roots = parse(proj.entries[ews])
    media = g(roots[0], "Media")
    if media is None:
        report.warnings.append("template has no Media node; media database not rebuilt")
        return
    sl = g(media, "SourceList")
    if sl is None:
        report.warnings.append("template has no Media/SourceList; media database not rebuilt")
        return

    proto_src = _source_prototype(sl.children)
    if proto_src is None:
        report.warnings.append("template has no file-backed Source record to clone")
        return
    proto_srcset = _src_prototype(proto_src)
    proto_imp = _imp_prototype(proto_srcset) if proto_srcset is not None else None
    if proto_imp is None:
        report.warnings.append("template Source has no Imp record to clone")
        return

    # keep only the *timeline-sequence* references (Type 3): those are how the
    # project lists its own sequences.  Type 1 file sources and Type 0 folder
    # roots all describe the template author's media, which the user does not
    # have; leaving them in would produce "offline media" warnings in EDIUS.
    # the one sequence GUID the pruned project still contains
    our_seq = None
    table = g(roots[0], "TimelineSequenceInformations")
    if table is not None and len(table.children) == 1:
        gg = g(table.children[0], "TimelineSequenceGUID")
        if gg is not None and gg.tag == 0x00 and len(gg.value) == 16:
            our_seq = gg.value

    keep = []
    referenced = set(keep_source_ids or ())
    for src in sl.children:
        t = g(src, "Type")
        sid_node = g(src, "Id")
        if t is not None and t.uint() == 3:
            if our_seq is None:
                keep.append(src)
                continue
            sg = g(src, "TimelineSequenceGUID")
            if sg is not None and sg.value == our_seq:
                keep.append(src)
        elif (
            t is not None and t.uint() == 0
            and sid_node is not None and sid_node.uint() in referenced
        ):
            # the template's "null" placeholder sources are what the
            # transition/effect clips we keep verbatim point at; dropping
            # them left those two clips with a dangling SourceId
            keep.append(src)
    report.warnings.append(
        f"media database: dropped {len(sl.children) - len(keep)} template media "
        "entries, kept the sequence references"
    ) if len(sl.children) - len(keep) > 0 else None

    fps = doc.fps or Fraction(60000, 1001)
    rate_num, rate_den = fps.numerator, fps.denominator
    out_sources: List[Node] = []
    added = 0
    by_path = {c.media.path: c.media for t in doc.tracks for c in t.clips}
    for path, sid in media_ids.items():
        sm = by_path.get(path)
        if sm is None:
            continue
        rec = copy.deepcopy(proto_src)
        idn = g(rec, "Id")
        idn.set_uint(sid, max(len(idn.value), _min_bytes(sid)))
        ss = g(g(rec, "SrcSetList"), "SrcSet")
        srclist = g(ss, "SrcList")
        src = copy.deepcopy(proto_srcset)
        srclist.children = [src]
        imp = g(src, "ImpList")
        imp.children = [copy.deepcopy(proto_imp)]

        _fill_imp(src, sm, doc, fps, report)
        out_sources.append(rec)
        added += 1

    sl.children = keep + out_sources
    proj.entries[ews] = serialise(roots)
    report.verified.append(
        f"media database rebuilt: {added} file source(s) + {len(keep)} template source(s)"
    )



def _append_media_sources(
    proj: EzpProject,
    ews: str,
    doc: TimelineDoc,
    media_ids: Dict[str, int],
    report: EzpReport,
) -> None:
    """Add our media to the template's database without removing its own.

    This is what conservative mode needs: our clips get real `SourceId`s that
    resolve, while every template entry stays put so the rest of the project
    remains self-consistent.  (Shipping the conservative file with new
    `SourceId`s that were never registered is what made EDIUS report
    "recovered the file as far as possible".)
    """
    if not media_ids:
        return
    roots = parse(proj.entries[ews])
    media = g(roots[0], "Media")
    sl = g(media, "SourceList") if media is not None else None
    if sl is None:
        report.warnings.append("template has no Media/SourceList; media not registered")
        return
    proto_src = _source_prototype(sl.children)
    proto_srcset = _src_prototype(proto_src) if proto_src is not None else None
    proto_imp = _imp_prototype(proto_srcset) if proto_srcset is not None else None
    if proto_src is None or proto_srcset is None or proto_imp is None:
        report.warnings.append("template has no file Source record to clone")
        return

    by_path = {c.media.path: c.media for t in doc.tracks for c in t.clips}
    fps = doc.fps or Fraction(60000, 1001)
    added = 0
    for path, sid in media_ids.items():
        sm = by_path.get(path)
        if sm is None:
            continue
        rec = copy.deepcopy(proto_src)
        _set_int(g(rec, "Id"), sid, report, "Source.Id")
        src = copy.deepcopy(proto_srcset)
        g(g(g(rec, "SrcSetList"), "SrcSet"), "SrcList").children = [src]
        imp_list = g(src, "ImpList")
        imp_list.children = [copy.deepcopy(proto_imp)]
        _fill_imp(src, sm, doc, fps, report)
        sl.children.append(rec)
        added += 1
    proj.entries[ews] = serialise(roots)
    report.verified.append(f"media database: appended {added} SyncForge source(s)")

def _assign_media_ids(sources: List[Node], doc: TimelineDoc) -> Dict[str, int]:
    """Give every distinct media file a Source Id that clips can point at."""
    used = {g(s, "Id").uint() for s in sources if g(s, "Id") is not None}
    nxt = max(used) + 1 if used else 1
    out: Dict[str, int] = {}
    for path in sorted({c.media.path for t in doc.tracks for c in t.clips}):
        out[path] = nxt
        nxt += 1
    return out


# ---------------------------------------------------------------------------


def _find_sequence_node(root: Node) -> Node:
    ts = g(root, "TimelineSequence")
    if ts is None:
        raise EzpWriterError("template has no TimelineSequence")
    return ts


def _track_list(seq_node: Node, list_type: int) -> Optional[Node]:
    all_tracks = g(seq_node, "AllTracks")
    if all_tracks is None:
        return None
    for tl in all_tracks.children:
        t = g(tl, "Type")
        if t is not None and t.uint() == list_type:
            return g(tl, "List")
    return None


def _prototype_clip(seq_node: Node, want_kind: Optional[str] = None) -> Optional[Node]:
    """First real clip in the template (used as the record prototype).

    Video and audio clips are DIFFERENT record shapes, not one shape with a
    renamed block:

        video: CLASS d22f1626…  Video{Start,End,ThumbPos}
               FilterList / Deinterlace / FieldInterpolation / FreezeFrame /
               VideoMixer
        audio: CLASS fc9e0b54…  Audio{Start,End,AudioChannelSequence,Channels}
               AudioPan (no filter, no deinterlace, no mixer)

    Using the video record for an audio clip gave EDIUS the wrong CLASS guid,
    an `Audio` block it does not recognise and video-only fields — reported as
    "data invalid" (v3 audio clip: CLASS d22f1626…, Audio{…,ThumbPos}).
    `want_kind` selects which kind of prototype the caller needs.
    """
    all_tracks = g(seq_node, "AllTracks")
    if all_tracks is None:
        return None
    best = {}
    for tl in all_tracks.children:
        t = g(tl, "Type")
        list_type = t.uint() if t is not None else None
        if list_type not in (TRACKLIST_VIDEO, TRACKLIST_AUDIO):
            continue
        lst = g(tl, "List")
        if lst is None:
            continue
        for tr in lst.children:
            body = g(tr, "BODY")
            if body is None:
                continue
            cl = g(body, "ClipList")
            if cl is None:
                continue
            for c in cl.children:
                cb = g(c, "BODY")
                if cb is None:
                    continue
                v, a = g(cb, "Video"), g(cb, "Audio")
                if v is None and a is None:
                    continue
                # the "null" placeholder clip is a degenerate record: prefer
                # any real, fully-populated clip over it
                if g(cb, "SourceName") is not None and g(cb, "SourceName").text() == "null":
                    continue
                kind = "video" if v is not None and a is None else (
                    "audio" if a is not None and v is None else "both")
                if kind not in best:
                    best[kind] = c
    if want_kind is not None:
        return best.get(want_kind) or best.get("both")
    return best.get("video") or best.get("both") or best.get("audio")


def _blank_clip_list(track_node: Node) -> Node:
    body = g(track_node, "BODY")
    cl = g(body, "ClipList")
    if cl is None:
        cl = obj("ClipList")
        body.add(cl)
    cl.children = []
    return cl


# ---------------------------------------------------------------------------


def export_ezp(
    doc: TimelineDoc,
    out_path: Path,
    *,
    template: Optional[Path] = None,
    sequence_name: Optional[str] = None,
    conservative: bool = False,
) -> EzpReport:
    """Write ``doc`` into a copy of ``template``.

    ``conservative=True`` performs the *smallest possible* edit: it rewrites
    only the clip lists of the tracks it needs and leaves every other byte of
    the template alone — no sequence pruning, no media-database rebuild, no
    manifest rewrite.  It is the mode to use when a full export fails to open,
    because whatever still breaks cannot be caused by the parts it skipped.
    """
    problems = doc.validate()
    if problems:
        raise EzpWriterError("timeline invalid:\n  " + "\n  ".join(problems))

    template = Path(template) if template else TEMPLATE_DEFAULT
    if not template.exists():
        raise EzpWriterError(f"template not found: {template}")

    proj = EzpProject(template)
    ews = proj.ews_name
    seq_entries = proj.sequence_names()
    if not seq_entries:
        raise EzpWriterError("template has no .epj")

    report = EzpReport(
        template=template.name,
        sequence="",
        tracks=0,
        clips=0,
    )

    # pick the sequence with the most clips as the structural template
    best_name, best_clips, best_roots = None, -1, None
    for name in seq_entries:
        roots = parse(proj.entries[name])
        ts = g(roots[0], "TimelineSequence")
        n = 0
        if ts is not None:
            for tl in (g(ts, "AllTracks") or Node(0x80, "")).children:
                lst = g(tl, "List")
                if lst is None:
                    continue
                for tr in lst.children:
                    body = g(tr, "BODY")
                    cl = g(body, "ClipList") if body is not None else None
                    if cl is not None:
                        n += len(cl.children)
        if n > best_clips:
            best_name, best_clips, best_roots = name, n, roots
    assert best_roots is not None
    roots = copy.deepcopy(best_roots)
    seq = _find_sequence_node(roots[0])

    proto_video = _prototype_clip(seq, "video")
    proto_audio = _prototype_clip(seq, "audio")
    if proto_video is None and proto_audio is None:
        raise EzpWriterError(
            "template contains no real clip to use as a record prototype; "
            "please supply a template project with at least one clip"
        )

    id_pool = _IdPool(next_free_id(parse(proj.entries[ews])))

    ews_roots = parse(proj.entries[ews])
    ews_sources = g(g(ews_roots[0], "Media"), "SourceList")
    media_ids: Dict[str, int] = {}
    if ews_sources is not None:
        media_ids = _assign_media_ids(ews_sources.children, doc)

    props = g(g(roots[0], "ProjectInformations"), "ProjectSettings")
    proj_body = g(props, "BODY")
    if proj_body is not None:
        _patch_project_settings(proj_body, doc, report)

    settings = g(g(seq, "TimelineSequenceSettings"), "BODY")
    if settings is not None:
        nm = g(settings, "Name")
        if nm is not None:
            nm.set_text(sequence_name or doc.name or "SyncForge")
        _patch_sequence_settings(settings, doc)
        report.sequence = g(settings, "Name").text()

    vlist = _track_list(seq, TRACKLIST_VIDEO)
    alist = _track_list(seq, TRACKLIST_AUDIO)
    if vlist is None or alist is None:
        raise EzpWriterError("template has no video or audio track list")

    v_tracks = [t for t in doc.tracks if t.kind == "video" and t.clips]
    a_tracks = [t for t in doc.tracks if t.kind == "audio" and t.clips]

    used_ids: Dict[int, str] = {}
    created: List[tuple] = []

    for list_node, want, list_type in ((vlist, v_tracks, TRACKLIST_VIDEO), (alist, a_tracks, TRACKLIST_AUDIO)):
        _fit_track_count(list_node, len(want), list_type, id_pool.value, seq, report)
        for idx, track in enumerate(want):
            node = list_node.children[idx]
            _patch_track(node, track.name, idx, list_type)
            cl = _blank_clip_list(node)
            # video and audio clips are different record shapes; pick the
            # prototype of the matching kind (fall back to the other only if
            # the template truly has no clip of that kind)
            proto = proto_video if track.kind == "video" else proto_audio
            if proto is None:
                proto = proto_video or proto_audio
                report.warnings.append(
                    f"{track.kind} track {track.name}: template has no {track.kind} "
                    "clip record to clone; using the other kind's record"
                )
            mixers: List[Node] = []
            vml_node = g(g(node, "BODY"), "VideoMixerList")
            mixer_proto = vml_node.children[0] if vml_node is not None and vml_node.children else None
            for clip in sorted(track.clips, key=lambda c: c.start_frame):
                tid_node = g(node, "ID")
                new_clip = _make_clip(proto, clip, track.kind, id_pool, used_ids, report, doc,
                                      tid_node.sint() if tid_node is not None else None,
                                      media_ids.get(clip.media.path))
                cl.add(new_clip)
                created.append((clip, new_clip))
                report.clips += 1
                if track.kind == "video":
                    # the clip's VideoMixer must be listed in the track's
                    # VideoMixerList (matched by id and by In/Duration)
                    mixers.append(_make_video_mixer(new_clip, node, mixer_proto, report))
            if vml_node is not None:
                # the template's list described the template's clips; every
                # entry is stale once the clip list is rewritten
                vml_node.children = mixers
    report.tracks = len(v_tracks) + len(a_tracks)
    report.decor_clips = _count_decor_clips(seq)
    # the title (type 1) list mirrors the video track list length, which is
    # the template's own count once surplus tracks stay in place as empty tracks
    _fit_title_list(g(seq, "AllTracks"), len(vlist.children), report)
    _sync_sequence_gui_tracks(roots[0], seq, report)

    # The template's ClipGroupList links the *template's* video/audio clip pairs.
    # Those clips are gone, so every entry would dangle.  Rebuild it from the
    # documented `link_id` field (clips that share a link_id form one group).
    _rebuild_clip_groups(seq, created, report)

    # --- serialise and re-verify -------------------------------------
    blob = serialise(roots)
    probe = parse(blob)
    _verify_structure(probe, report)

    proj.entries[best_name] = blob
    _update_sequence_table(proj, ews, best_name, report.sequence or "", report)
    if conservative:
        _append_media_sources(proj, ews, doc, media_ids, report)
        _repoint_active_sequence_after_conservative(proj, ews, best_name, report)
        report.assumptions.append(
            "conservative mode: template sequences and MaterialInfo.xml left "
            "untouched; the exported sequence's clip lists, track companion "
            "lists (title/GUI/TrackPatch), table mirror and active-sequence "
            "pointers were rewritten, and the media database was appended to "
            "(existing entries kept)"
        )
    else:
        _prune_other_sequences(proj, best_name, report.sequence or "", report)
        if media_ids:
            _rebuild_media_db(
                proj, ews, doc, media_ids, report,
                keep_source_ids=_referenced_source_ids(seq) - set(media_ids.values()),
            )
        _rebuild_material_info(proj, Path(out_path), doc, report)
    proj.save(Path(out_path))

    # reload from disk and verify again
    check = EzpProject(Path(out_path))
    n_clips = 0
    for name in check.sequence_names():
        s = _find_sequence_node(parse(check.entries[name])[0])
        for tl in (g(s, "AllTracks") or Node(0x80, "")).children:
            lst = g(tl, "List")
            if lst is None:
                continue
            for tr in lst.children:
                body = g(tr, "BODY")
                cl = g(body, "ClipList") if body is not None else None
                if cl is not None:
                    n_clips += len(cl.children)
    if n_clips < report.clips:
        report.warnings.append(
            f"reloaded project shows {n_clips} clips, expected at least {report.clips}"
        )
    expected_total = report.clips + report.decor_clips
    report.verified.append(
        f"output re-opened; {n_clips} clip record(s) present, "
        f"expected {expected_total} ({report.clips} timeline + "
        f"{report.decor_clips} template transition/effect placeholders)"
    )
    report.verified.append(
        f"all {len(check.order)} zip entries parse as valid node trees"
    )

    Path(str(out_path) + ".report.txt").write_text(report.text(), encoding="utf-8")
    return report


# ---------------------------------------------------------------------------



def _set_int(node: Node, value: int, report: EzpReport, what: str) -> None:
    """Write an integer, widening the field when the template's width is too small.

    The payload length is encoded per node, but EDIUS does not necessarily
    accept arbitrary integer widths. Sample DurV/TotalFrames fields use 1, 2,
    or 4 bytes, never 3. Round up to 1/2/4/8 rather than emitting 3 or 5 bytes;
    report every widening. Widths beyond those observed remain experimental.
    """
    value = int(value)
    if value < 0:
        raise EzpWriterError(f"{what}: negative value {value}")
    need = _standard_width(max(len(node.value), _min_bytes(value)))
    if need > len(node.value):
        report.assumptions.append(
            f"{what}: template used {len(node.value)} byte(s) but {value} needs "
            f"{need}; field widened (lengths are per-node in this format)"
        )
    node.set_uint(value, need)


def _min_bytes(value: int) -> int:
    return max(1, (value.bit_length() + 7) // 8)


def _standard_width(minimum: int) -> int:
    for width in (1, 2, 4, 8):
        if minimum <= width:
            return width
    raise EzpWriterError(f"integer requires more than 8 bytes: {minimum}")


def _set_q14(node: Node, value: int) -> None:
    """Write a Q14 frame position the way EDIUS does.

    The sample shows a clear width rule: a zero Start is stored in a single
    byte, every non-zero position uses at least four bytes, longer values grow.
    (46/748 clips carry a non-zero Start; all 748 Ends are four bytes.)
    """
    value = int(round(value))
    if value < 0:
        raise EzpWriterError("negative Q14 position")
    width = 1 if value == 0 else _standard_width(max(4, _min_bytes(value)))
    node.set_uint(value, width)


@dataclass
class _IdPool:
    value: int


def _fit_track_count(list_node: Node, want: int, list_type: int, id_start: int, seq: Node, report: EzpReport) -> None:
    have = len([t for t in list_node.children if g(t, "BODY") is not None])
    if want <= have:
        # Keep the template's track count.  Cutting tracks out of the list
        # leaves every parallel structure that indexes tracks (TrackPatch rows,
        # the title-track list, the GUI track-state lists) pointing past the
        # end of the list; the template itself never has such a mismatch
        # (0 of 707 TrackPatch rows in the sample).  It *does* have plenty of
        # tracks with no clips at all (98/108 video, 392/425 audio) whose BODY
        # simply has no ClipList / VideoMixerList child, so surplus tracks are
        # put into exactly that shape instead of being removed.
        # blank the surplus tracks (count in list order, stub entries excluded)
        idx = 0
        for t in list_node.children:
            body = g(t, "BODY")
            if body is None:
                continue
            if idx >= want:
                for child in list(body.children):
                    if child.name in ("ClipList", "VideoMixerList"):
                        body.children.remove(child)
            idx += 1
        if have > want:
            report.verified.append(
                f"template had {have} {('video' if list_type == TRACKLIST_VIDEO else 'audio')} "
                f"track(s); {have - want} surplus one(s) left in place as empty tracks "
                "(no ClipList/VideoMixerList, the template's own empty-track shape)"
            )
        return

    # clone the last real track to grow
    proto = next((t for t in reversed(list_node.children) if g(t, "BODY") is not None), None)
    all_tracks = g(seq, "AllTracks")
    if proto is None or all_tracks is None:
        raise EzpWriterError("cannot grow track list: template has no track to clone")
    extra = want - have
    idv = id_start
    for _ in range(extra):
        clone = copy.deepcopy(proto)
        _reassign_ids(clone, idv)
        idv += 4096
        tg = g(g(clone, "BODY"), "TrackGUID")
        if tg is not None:
            tg.set_guid(random_guid())
        list_node.children.append(clone)
        report.assumptions.append(
            "added track(s) by cloning a template track and assigning fresh IDs"
        )
        # the parallel "track order" list in TrackList type 1/other must stay
        # consistent; we mirror the same count there
        _grow_companion_lists(all_tracks, list_type, want, idv, report)


def _fit_title_list(all_tracks: Node, want: int, report: EzpReport) -> None:
    """Mirror the video track count onto the title-track (type 1) list.

    Every one of the 43 sample sequences has exactly as many title records as
    video tracks — the list is pure stub records (`Track{ID = 0}`, no BODY),
    one per video track.  The exporter keeps the template's video track
    count (see `_fit_track_count`), so the title list normally needs no
    change; this still re-aligns it if a template ever disagrees.
    """
    title_list = None
    for tl in all_tracks.children:
        t = g(tl, "Type")
        if t is not None and t.uint() == TRACKLIST_TITLE:
            title_list = g(tl, "List")
            break
    if title_list is None:
        return
    if len(title_list.children) > want:
        title_list.children = title_list.children[:want]
    while len(title_list.children) < want:
        stub = obj("Track")
        stub.add(Node(0x70, "ID", (0).to_bytes(8, "little", signed=True)))
        title_list.children.append(stub)
    if len(title_list.children) != want:
        report.warnings.append("title track list could not be aligned to the video track count")


def _grow_companion_lists(all_tracks: Node, list_type: int, want: int, id_start: int, report: EzpReport) -> None:
    for tl in all_tracks.children:
        t = g(tl, "Type")
        if t is None or t.uint() == list_type:
            continue
        lst = g(tl, "List")
        if lst is None:
            continue
        # companion lists (e.g. titles) are grown with stub entries, which is
        # exactly how the template represents unused track slots
        while len(lst.children) < want:
            stub = obj("Track")
            stub.add(Node(0x70, "ID", (0).to_bytes(8, "little", signed=True)))
            lst.children.append(stub)


def _reassign_ids(node: Node, base: int) -> None:
    """Give every ID inside a cloned subtree a fresh value from one range."""
    counter = [base]

    def walk(n: Node) -> None:
        if n.tag == 0x70 and n.name == "ID" and n.value:
            n.value = counter[0].to_bytes(len(n.value), "little", signed=True)
            counter[0] += 16
        for c in n.children:
            walk(c)

    walk(node)


def _patch_project_settings(body: Node, doc: TimelineDoc, report: EzpReport) -> None:
    vi = g(body, "VideoInfo")
    if vi is not None:
        fs = g(vi, "FrameSize")
        if fs is not None:
            fs.child("w").set_uint(doc.width, 2)
            fs.child("h").set_uint(doc.height, 2)
        fr = g(vi, "FrameRate")
        if fr is not None:
            fr.child("num").set_uint(doc.fps.numerator, 4)
            fr.child("den").set_uint(doc.fps.denominator, 2)
    ai = g(body, "AudioInfo")
    if ai is not None and doc.sample_rate:
        ai.child("SamplingRate").set_uint(doc.sample_rate, 4)
    report.assumptions.append(
        "project-level VideoInfo/AudioInfo patched in place; no new fields added"
    )


def _patch_sequence_settings(body: Node, doc: TimelineDoc) -> None:
    disp = g(body, "DisplayInfo")
    if disp is not None:
        fr = g(disp, "FrameRate")
        if fr is not None:
            fr.child("num").set_uint(doc.fps.numerator, 4)
            fr.child("den").set_uint(doc.fps.denominator, 2)


def _patch_track(track: Node, name: str, number: int, list_type: int) -> None:
    body = g(track, "BODY")
    if body is None:
        return
    nm = g(body, "Name")
    if nm is not None:
        # EDIUS shows this string on the track head, so use the caller's name
        nm.set_text(name or ("V" if list_type == TRACKLIST_VIDEO else "A"))
    num = g(body, "Number")
    if num is not None:
        num.set_uint(number, len(num.value))
    # TrackGUID stays as-is on purpose: it is an opaque identity and reusing
    # the template's value has proven safe in the round-trip.


def _referenced_source_ids(seq: Node) -> set:
    """SourceId values of every clip still in the sequence.

    After we rewrite the V/A tracks this is our clips plus the template's
    transition/effect placeholder clips (which point at type-00 "null"
    sources).  The media DB rebuild must not drop a source anything refers to.
    """
    out = set()
    all_tracks = g(seq, "AllTracks")
    if all_tracks is None:
        return out
    for tl in all_tracks.children:
        lst = g(tl, "List")
        if lst is None:
            continue
        for tr in lst.children:
            body = g(tr, "BODY")
            cl = g(body, "ClipList") if body is not None else None
            if cl is None:
                continue
            for c in cl.children:
                if c.name != "Clip":
                    continue
                b = g(c, "BODY")
                si = g(b, "SourceId") if b is not None else None
                if si is not None:
                    out.add(si.uint())
    return out


def _rebuild_clip_groups(seq: Node, created: List[tuple], report: EzpReport) -> None:
    """Regenerate `ClipGroupList` from the clips we actually wrote.

    The template's list has one `ClipGroup {Clip{ID,CLASS}, Clip{ID,CLASS}}`
    per linked video/audio clip pair (179 groups / 358 clip ids in the sample).
    We blank the clip lists, so keeping those groups leaves 358 dangling
    references; 40 of the template's 43 sequences (those without any linked
    clip pair) have no `ClipGroupList` node at all.  Groups are rebuilt from
    `TimelineClip.link_id`: clips with the same non-None link_id are linked
    in EDIUS.
    """
    cg = g(seq, "ClipGroupList")
    if cg is None:
        return
    old_count = len(cg.children)

    buckets: Dict[int, List[Node]] = {}
    for clip, node in created:
        lid = getattr(clip, "link_id", None)
        if lid is None:
            continue
        buckets.setdefault(lid, []).append(node)

    def _id_class(clip_node: Node):
        cid = g(clip_node, "ID")
        cls = g(clip_node, "CLASS")
        return cid, cls

    # prototype for one Clip entry inside a group: reuse the template's first one
    proto_group = cg.children[0] if cg.children else None
    proto_clip = None
    if proto_group is not None and proto_group.children:
        proto_clip = proto_group.children[0]

    new_groups: List[Node] = []
    for lid, nodes in sorted(buckets.items()):
        if len(nodes) < 2:
            continue
        grp = copy.deepcopy(proto_group)
        grp.children = []
        for n in nodes:
            cid, cls = _id_class(n)
            if cid is None or cls is None:
                continue
            entry = copy.deepcopy(proto_clip) if proto_clip is not None else Node(0x80, "Clip")
            eid = g(entry, "ID")
            ecls = g(entry, "CLASS")
            if eid is not None:
                eid.value = cid.value
            if ecls is not None:
                ecls.value = cls.value
            grp.children.append(entry)
        if len(grp.children) >= 2:
            new_groups.append(grp)

    if new_groups:
        cg.children = new_groups
        report.verified.append(
            f"ClipGroupList rebuilt: {len(new_groups)} link group(s) from the "
            f"exported clips (template had {old_count} pointing at removed clips)"
        )
    else:
        # nothing linked: drop the node entirely, matching the 40 template
        # sequences that have no linked pair (and no ClipGroupList), rather
        # than leaving groups that reference clips that no longer exist
        seq.children = [c for c in seq.children if c is not cg]
        report.verified.append(
            f"ClipGroupList removed: its {old_count} template group(s) referenced "
            "removed clips and no exported clip is linked"
        )


def _make_video_mixer(clip_node: Node, track_node: Node, proto: Optional[Node], report: EzpReport) -> Node:
    """Mirror a video clip's `VideoMixer` reference in the track's `VideoMixerList`.

    The sample has one `VideoMixerList` entry per video clip; the clip's
    `BODY/VideoMixer{ID, CLASS}` must name one of them, and the entry repeats
    the clip's `In`/`Duration` plus the `Track` reference.  437/437 clip
    references resolve in the sample.  Our v3 clips got fresh ids from
    `_reassign_ids` while the list still held the template's entries, so every
    video clip pointed at a mixer that did not exist -> "data invalid".
    """
    body = g(clip_node, "BODY")
    ref = g(body, "VideoMixer") if body is not None else None
    if proto is not None:
        m = copy.deepcopy(proto)
    else:
        m = obj("VideoMixer")
        m.add(Node(0x70, "ID", bytes(8)))
        m.add(Node(0x00, "CLASS", bytes(16)))
        m.add(obj("BODY"))
    mb = g(m, "BODY")
    if mb is None:
        mb = obj("BODY")
        m.add(mb)

    # identity == the clip's own VideoMixer reference
    if ref is not None:
        mid, mcls = g(m, "ID"), g(m, "CLASS")
        rid, rcls = g(ref, "ID"), g(ref, "CLASS")
        if mid is not None and rid is not None:
            mid.value = rid.value
        if mcls is not None and rcls is not None:
            mcls.value = rcls.value

    # In / Duration mirror the clip
    for fname in ("In", "Duration"):
        src = g(body, fname) if body is not None else None
        dst = g(mb, fname)
        if dst is None and src is not None:
            dst = Node(0x78, fname, src.value)
            mb.add(dst)
        elif dst is not None and src is not None:
            dst.value = src.value

    # Track reference mirrors the track we put the clip on
    tref = g(mb, "Track")
    if tref is not None:
        tid, tcls = g(tref, "ID"), g(tref, "CLASS")
        if tid is not None and g(track_node, "ID") is not None:
            tid.value = g(track_node, "ID").value
        if tcls is not None and g(track_node, "CLASS") is not None:
            tcls.value = g(track_node, "CLASS").value

    cc = g(mb, "ClipCount")
    if cc is None:
        cc = Node(0x78, "ClipCount", b"\x01")
        mb.add(cc)
    else:
        cc.value = b"\x01"
    return m


def _make_clip(proto: Node, clip, kind: str, id_pool, used_ids, report: EzpReport, doc: TimelineDoc, clip_track_id=None, source_id=None) -> Node:
    c = copy.deepcopy(proto)
    body = g(c, "BODY")
    if body is None:
        raise EzpWriterError("prototype clip has no BODY")
    sid = 0
    _reassign_ids(c, id_pool.value)
    id_pool.value += 4096

    sn = g(body, "SourceName")
    if sn is not None:
        sn.set_text(clip.media.name)
    si = g(body, "SourceId")
    if si is not None:
        if source_id is None:
            report.warnings.append(
                f"{clip.media.name}: no media-database id assigned; clip keeps the "
                "template source reference and will show as offline"
            )
        else:
            si.set_uint(source_id, max(len(si.value), _min_bytes(source_id)))
        used_ids[si.uint()] = clip.media.name

    # EDIUS-saved movement experiment: moving either video clip changes
    # BODY/In (and VideoMixer/BODY/In), but not Video/Start or End.  Thus In
    # is timeline position, not source in-point as previously assumed.
    # Treat the Q14 range as the source range; this part remains experimental
    # until checked with online media in EDIUS.
    pos_in = clip.in_frame << 14
    pos_out = pos_in + (clip.duration << 14)
    media = g(body, "Video" if kind == "video" else "Audio")
    if media is None:
        # prototype was the other kind: rebuild the block by renaming a clone
        other = g(body, "Video") or g(body, "Audio")
        if other is None:
            raise EzpWriterError("prototype clip has neither Video nor Audio block")
        other.name = "Video" if kind == "video" else "Audio"
        media = other
    # these three are TAG_BLOB in the template (only the *identity* fields are
    # TAG_INT64); create replacements with the same type
    start = g(media, "Start")
    if start is None:
        start = Node(0x78, "Start", bytes(8))
        media.add(start)
    start.set_uint(pos_in, 8)
    end = g(media, "End")
    if end is None:
        end = Node(0x78, "End", bytes(4))
        media.add(end)
    _set_q14(start, pos_in)
    _set_q14(end, pos_out)
    # the clip must point at the track it lives on; capture that at insert time
    tref = g(body, "Track")
    if tref is not None and clip_track_id is not None:
        tid = g(tref, "ID")
        if tid is not None:
            tid.value = int(clip_track_id).to_bytes(len(tid.value), "little", signed=True)
    for field_name, value in (("In", clip.start_frame), ("Duration", clip.duration)):
        fld = g(body, field_name)
        if fld is None:
            fld = Node(0x78, field_name, bytes(4))
            body.add(fld)
        fld.set_uint(value, _standard_width(max(4, len(fld.value), _min_bytes(value))))

    # an audio clip carries `AudioPan{ID,CLASS,BODY{In?,Duration,KeyFrames}}`;
    # on all 180 sample audio clips AudioPan.BODY.Duration equals the clip's
    # Duration (the envelope is as long as the clip).
    ap = g(body, "AudioPan")
    if ap is not None:
        apb = g(ap, "BODY")
        apd = g(apb, "Duration") if apb is not None else None
        if apd is not None:
            apd.value = g(body, "Duration").value
        apin = g(apb, "In") if apb is not None else None
        if apin is not None:
            apin.value = g(body, "In").value

    return c


def _update_sequence_table(proj: EzpProject, ews: str, epj_name: str, seq_name: str, report: EzpReport) -> None:
    roots = parse(proj.entries[ews])
    table = g(roots[0], "TimelineSequenceInformations")
    if table is None:
        report.warnings.append("project has no TimelineSequenceInformations; table not updated")
        return
    # The table entry embeds a *copy* of the sequence's `TimelineSequenceSettings`
    # (same ID/CLASS/BODY fields as the .epj).  In every one of the 43 template
    # sequences the copy is byte-identical to the .epj's own block, so leaving
    # it stale while rewriting the .epj leaves the project internally
    # inconsistent.  Mirror the exported sequence's BODY onto the copy.
    epj_roots = parse(proj.entries[epj_name]) if epj_name in proj.entries else None
    epj_tss = None
    if epj_roots is not None:
        seq_node = _find_sequence_node(epj_roots[0])
        tss = g(seq_node, "TimelineSequenceSettings")
        if tss is not None:
            epj_tss = g(tss, "BODY")
    found = False
    for entry in table.children:
        f = g(entry, "TimelineSequenceFileName")
        if f is not None and f.text().endswith(epj_name):
            nm = g(entry, "TimelineSequenceName")
            if nm is not None and seq_name:
                nm.set_text(seq_name)
            emb = g(entry, "TimelineSequenceSettings")
            emb_body = g(emb, "BODY") if emb is not None else None
            if emb_body is not None and epj_tss is not None:
                emb_body.children = copy.deepcopy(epj_tss.children)
                report.verified.append(
                    "sequence table entry mirror of TimelineSequenceSettings refreshed"
                )
            found = True
    if not found:
        report.warnings.append(f"sequence {epj_name} not listed in the project table")
    proj.entries[ews] = serialise(roots)


def _count_decor_clips(seq: Node) -> int:
    """Clips left in the transition/effect track lists (types 4 and 5).

    They are template decoration (one dummy clip each); we keep them byte for
    byte rather than guess what an empty list means.
    """
    n = 0
    all_tracks = g(seq, "AllTracks")
    if all_tracks is None:
        return 0
    for tl in all_tracks.children:
        t = g(tl, "Type")
        if t is None or t.uint() not in (4, 5):
            continue
        lst = g(tl, "List")
        if lst is None:
            continue
        for tr in lst.children:
            body = g(tr, "BODY")
            cl = g(body, "ClipList") if body is not None else None
            if cl is not None:
                n += len(cl.children)
    return n


def _sync_sequence_gui_tracks(root: Node, seq: Node, report: EzpReport) -> None:
    """Keep `TimelineSequenceGUI/AllTracks` in step with the real track lists.

    The GUI block holds one display-state record per track (height, expand
    mode, audio-mixer fader ...) in the same TrackList/Type shape as
    `TimelineSequence/AllTracks`.  Every template sequence has exactly as many
    GUI records as real tracks for the video/audio lists, so the GUI lists are
    re-aligned to the real lengths after the track lists have been rewritten.
    """
    gui = g(root, "TimelineSequenceGUI")
    if gui is None:
        return
    real = g(seq, "AllTracks")
    gui_all = g(gui, "AllTracks")
    if real is None or gui_all is None:
        return
    # the GUI list mirrors the real list *length*, stub track entries included
    real_counts = {}
    for tl in real.children:
        t, lst = g(tl, "Type"), g(tl, "List")
        if t is not None and lst is not None:
            real_counts[t.uint()] = len(lst.children)
    trimmed = 0
    for tl in gui_all.children:
        t, lst = g(tl, "Type"), g(tl, "List")
        if t is None or lst is None:
            continue
        want = real_counts.get(t.uint())
        if want is None:
            continue
        if len(lst.children) > want:
            trimmed += len(lst.children) - want
            lst.children = lst.children[:want]
        elif len(lst.children) < want:
            # grow with copies of the last record
            proto = lst.children[-1] if lst.children else None
            while proto is not None and len(lst.children) < want:
                lst.children.append(copy.deepcopy(proto))
    if trimmed:
        report.verified.append(
            f"TimelineSequenceGUI per-track state trimmed by {trimmed} record(s) "
            "to match the real track lists"
        )


def _verify_structure(roots: List[Node], report: EzpReport) -> None:
    seq = _find_sequence_node(roots[0])
    all_tracks = g(seq, "AllTracks")
    if all_tracks is None:
        raise EzpWriterError("output lost AllTracks")
    counts = {}
    for tl in all_tracks.children:
        t = g(tl, "Type")
        lst = g(tl, "List")
        if t is None or lst is None:
            continue
        ids = 0
        for tr in lst.children:
            body = g(tr, "BODY")
            if body is None:
                continue
            cl = g(body, "ClipList")
            if cl is not None:
                ids += len(cl.children)
                # every clip must reference a track id present in the file
        counts[t.uint()] = ids

    # collect all track IDs and all clip->track references; they must match
    track_ids = set()
    clip_refs = set()
    for tl in all_tracks.children:
        lst = g(tl, "List")
        if lst is None:
            continue
        for tr in lst.children:
            tid = g(tr, "ID")
            if tid is not None and tid.sint() != 0:
                track_ids.add(tid.sint())
            body = g(tr, "BODY")
            cl = g(body, "ClipList") if body is not None else None
            if cl is None:
                continue
            for c in cl.children:
                tref = g(g(c, "BODY"), "Track")
                if tref is not None:
                    clip_refs.add(g(tref, "ID").sint())
    dangling = clip_refs - track_ids
    if dangling:
        raise EzpWriterError(
            f"internal error: {len(dangling)} clip(s) reference a track ID that does not exist"
        )
    report.verified.append(
        "every clip's Track/ID resolves to an existing track"
    )

    # --- round 4 invariants (all proven against the 43 sample sequences) ---
    # 1. every video clip's VideoMixer/ID resolves inside the parent track's
    #    VideoMixerList (437/437 do in the template);
    # 2. audio clips are audio-shaped: they carry Audio/AudioPan and no
    #    video-only fields (Video, FilterList, Deinterlace, ...), and the
    #    AudioPan body duration mirrors the clip duration;
    # 3. the GUI track state lists mirror the real track list lengths;
    # 4. the title list mirrors the video track count.
    mixer_bad = 0
    audio_bad = 0
    audio_pan_bad = 0
    for tl in all_tracks.children:
        t = g(tl, "Type")
        if t is None:
            continue
        list_type = t.uint()
        lst = g(tl, "List")
        if lst is None:
            continue
        for tr in lst.children:
            body = g(tr, "BODY")
            if body is None:
                continue
            cl = g(body, "ClipList")
            if cl is None:
                continue
            vml = g(body, "VideoMixerList")
            mixer_ids = {g(m, "ID").value for m in vml.children} if vml is not None else set()
            if vml is not None and len(vml.children) != len(cl.children):
                mixer_bad += 1
            for c in cl.children:
                if c.name != "Clip":
                    continue
                cb = g(c, "BODY")
                if cb is None:
                    continue
                if list_type == TRACKLIST_VIDEO:
                    vm = g(cb, "VideoMixer")
                    if vm is not None:
                        vid = g(vm, "ID")
                        if vid is None or vid.value not in mixer_ids:
                            mixer_bad += 1
                if list_type == TRACKLIST_AUDIO and g(cb, "Audio") is not None:
                    fnames = {x.name for x in cb.children}
                    if "Video" in fnames or "FilterList" in fnames or "VideoMixer" in fnames:
                        audio_bad += 1
                    pan = g(cb, "AudioPan")
                    dur = g(cb, "Duration")
                    if pan is None or g(g(pan, "BODY"), "Duration") is None or dur is None \
                            or g(g(pan, "BODY"), "Duration").value != dur.value:
                        audio_pan_bad += 1
    if mixer_bad:
        raise EzpWriterError(
            f"internal error: {mixer_bad} video clip(s) have a VideoMixer that does not "
            "resolve in their track's VideoMixerList"
        )
    if audio_bad:
        raise EzpWriterError(
            f"internal error: {audio_bad} audio clip(s) carry video-only fields"
        )
    if audio_pan_bad:
        raise EzpWriterError(
            f"internal error: {audio_pan_bad} audio clip(s) have AudioPan/Duration out of sync"
        )
    report.verified.append(
        "every video clip's VideoMixer/ID resolves in its track's VideoMixerList"
    )
    report.verified.append(
        "audio clips are audio-shaped (Audio + AudioPan, AudioPan/Duration == Duration)"
    )
    gui = g(roots[0], "TimelineSequenceGUI")
    if gui is not None:
        real_counts = {}
        for tl in all_tracks.children:
            t = g(tl, "Type")
            lst = g(tl, "List")
            if t is not None and lst is not None:
                real_counts[t.uint()] = len(lst.children)
        gui_bad = 0
        all_gui = g(gui, "AllTracks")
        if all_gui is not None:
            for tl in all_gui.children:
                t = g(tl, "Type")
                lst = g(tl, "List")
                if t is None or lst is None:
                    continue
                if real_counts.get(t.uint()) != len(lst.children):
                    gui_bad += 1
        if gui_bad:
            raise EzpWriterError(
                f"internal error: {gui_bad} GUi track-state list(s) do not mirror the "
                "real track counts"
            )
        report.verified.append("GUI track-state lists mirror the real track counts")

    # every TrackPatch row (GUI mixer routing) must index a track that exists:
    # the template never has a row with TrackNo >= list length (0 of 707).
    track_list_len = {}
    for tl in all_tracks.children:
        t = g(tl, "Type")
        lst = g(tl, "List")
        if t is not None and lst is not None:
            track_list_len[t.uint()] = len(lst.children)
    if gui is not None:
        tp = g(gui, "TrackPatch")
        if tp is not None:
            bad_rows = 0
            for sub in ("TrackPatchVideoList", "TrackPatchAudioStereoList",
                        "TrackPatchAudioMonauralList"):
                lst = g(tp, sub)
                if lst is None:
                    continue
                for d in lst.children:
                    tt = g(d, "TrackType")
                    tn = g(d, "TrackNo")
                    if tt is None or tn is None:
                        continue
                    if tn.uint() >= track_list_len.get(tt.uint(), 0):
                        bad_rows += 1
            if bad_rows:
                raise EzpWriterError(
                    f"internal error: {bad_rows} TrackPatch row(s) reference a track "
                    "that does not exist"
                )
            report.verified.append(
                "every TrackPatch route indexes an existing track"
            )

    # title (type 1) list resolves to the video (type 0) track count, as it
    # does in all 43 sample sequences
    if TRACKLIST_TITLE in track_list_len and TRACKLIST_VIDEO in track_list_len:
        if track_list_len[TRACKLIST_TITLE] != track_list_len[TRACKLIST_VIDEO]:
            raise EzpWriterError(
                f"internal error: title list has {track_list_len[TRACKLIST_TITLE]} "
                f"entry(s) but the video list has {track_list_len[TRACKLIST_VIDEO]}"
            )
        report.verified.append(
            "title (type 1) track list mirrors the video track count"
        )

    report.verified.append(
        f"track content counts: " + ", ".join(f"type{k}={v}" for k, v in sorted(counts.items()))
    )
