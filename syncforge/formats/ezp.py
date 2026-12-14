"""High-level model of an EDIUS `.ezp` project.

Only the parts SyncForge needs are modelled:

* project settings (fps, size, audio format)
* the sequence table
* per sequence: tracks and their clip lists, with clip in-/out-points

The writer is deliberately **template + patch**: it never fabricates structural
objects from scratch.  See docs/EZP_FORMAT.md §7–8 for the reasons.
"""
from __future__ import annotations

import io
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .ezpcodec import EzpCodecError, Node, blob, guid, obj, parse, random_guid, serialise, uint_blob
from .zipwriter import ZipEntry, read_ut_times, write_zip

# ---------------------------------------------------------------------------
# constants observed in the sample (docs/EZP_FORMAT.md §2–4)

CLS_TRACK = "0840581c-1355-452b-8f98-c790560c349c"
CLS_CLIP = "26162fd2-873c-4e81-a92c-6a4180f2928b"
CLS_SEQUENCE_SETTINGS = "c5eed043-a7f3-4de7-98f9-b0e104adb870"
CLS_PROJECT_SETTINGS = "a5d103f6-7418-4674-aa1c-448cfadf9c72"

TRACKLIST_VIDEO = 0
TRACKLIST_TITLE = 1
TRACKLIST_AUDIO = 2
TRACKLIST_UNKNOWN3 = 3
TRACKLIST_TRANSITION = 4
TRACKLIST_UNKNOWN5 = 5
TRACKLIST_EMPTY6 = 6
TRACKLIST_EMPTY7 = 7

TRACK_NAME_BY_TYPE = {
    TRACKLIST_VIDEO: "V",
    TRACKLIST_TITLE: "T",
    TRACKLIST_AUDIO: "A",
    TRACKLIST_TRANSITION: "T",
}


class EzpError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# node helpers


def g(node: Optional[Node], name: str) -> Optional[Node]:
    if node is None:
        return None
    return node.child(name)


def gun(node: Optional[Node], name: str, default=0) -> int:
    c = g(node, name)
    return c.uint() if c is not None else default


def _find_all(node: Node, name: str) -> List[Node]:
    out: List[Node] = []
    for c in node.children:
        if c.name == name:
            out.append(c)
        if c.is_container:
            out.extend(_find_all(c, name))
    return out


def _max_id(nodes: List[Node]) -> int:
    best = 0
    stack = list(nodes)
    while stack:
        n = stack.pop()
        if n.name == "ID" and n.tag == 0x70 and n.value:
            v = n.sint()
            if 0 < v < 2 ** 62 and v > best:
                best = v
        if n.is_container:
            stack.extend(n.children)
    return best


# ---------------------------------------------------------------------------
# plain data classes


@dataclass
class ClipRecord:
    source_name: str
    source_id: int
    in_frame: int
    duration: int
    kind: str  # "video" | "audio"
    end_q14: int = 0
    start: int = 0


@dataclass
class TrackRecord:
    list_type: int
    number: int
    name: str
    track_guid: str
    clips: List[ClipRecord] = field(default_factory=list)
    node: Optional[Node] = None


@dataclass
class SequenceRecord:
    guid: str
    name: str
    fps_num: int
    fps_den: int
    tracks: List[TrackRecord] = field(default_factory=list)
    node: Optional[Node] = None


@dataclass
class ProjectSettings:
    width: int
    height: int
    fps_num: int
    fps_den: int
    sample_rate: int
    channels: int
    bit_depth: int

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den if self.fps_den else 0.0


# ---------------------------------------------------------------------------
# read side


def _settings_from_body(body: Node) -> Optional[ProjectSettings]:
    vi = g(body, "VideoInfo")
    ai = g(body, "AudioInfo")
    if vi is None:
        return None
    fs = g(vi, "FrameSize")
    fr = g(vi, "FrameRate")
    return ProjectSettings(
        width=gun(fs, "w"),
        height=gun(fs, "h"),
        fps_num=gun(fr, "num"),
        fps_den=gun(fr, "den"),
        sample_rate=gun(ai, "SamplingRate"),
        channels=gun(ai, "ChannelCount"),
        bit_depth=gun(ai, "BitsPerSample"),
    )


def _clip_records(track_body: Node, list_type: int) -> List[ClipRecord]:
    cl = g(track_body, "ClipList")
    out: List[ClipRecord] = []
    if cl is None:
        return out
    kind = "video" if list_type == TRACKLIST_VIDEO else "audio"
    for c in cl.children:
        body = g(c, "BODY")
        if body is None:
            continue
        media = g(body, "Video") or g(body, "Audio")
        src_name = g(body, "SourceName")
        out.append(
            ClipRecord(
                source_name=src_name.text() if src_name is not None else "",
                source_id=gun(body, "SourceId", -1),
                in_frame=gun(body, "In"),
                duration=gun(body, "Duration"),
                kind=kind,
                end_q14=gun(media, "End"),
                start=gun(media, "Start"),
            )
        )
    return out


def read_sequence(epj_bytes: bytes) -> SequenceRecord:
    roots = parse(epj_bytes)
    root = roots[0]
    ts = g(root, "TimelineSequence")
    if ts is None:
        raise EzpError("not an EDIUS sequence file (no TimelineSequence)")
    settings_body = g(g(ts, "TimelineSequenceSettings"), "BODY")
    disp = g(settings_body, "DisplayInfo")
    fr = g(disp, "FrameRate")
    name = g(settings_body, "Name")
    seq = SequenceRecord(
        guid=g(ts, "TimelineSequenceGUID").guid(),
        name=name.text() if name is not None else "",
        fps_num=gun(fr, "num"),
        fps_den=gun(fr, "den"),
        node=ts,
    )
    all_tracks = g(ts, "AllTracks")
    if all_tracks is not None:
        for tlist in all_tracks.children:
            lt = gun(tlist, "Type")
            lst = g(tlist, "List")
            if lst is None:
                continue
            for tr in lst.children:
                body = g(tr, "BODY")
                if body is None:  # stub
                    continue
                nm = g(body, "Name")
                tg = g(body, "TrackGUID")
                seq.tracks.append(
                    TrackRecord(
                        list_type=lt,
                        number=gun(body, "Number"),
                        name=nm.text() if nm is not None else "",
                        track_guid=tg.guid() if tg is not None else "",
                        clips=_clip_records(body, lt),
                        node=tr,
                    )
                )
    return seq


# ---------------------------------------------------------------------------
# project container


class EzpProject:
    """A .ezp opened in memory (all entries kept as raw bytes)."""

    def __init__(self, path: Optional[Path] = None, data: Optional[bytes] = None):
        if data is None:
            if path is None:
                raise ValueError("need path or data")
            with open(path, "rb") as fh:
                data = fh.read()
        self.source_path = Path(path) if path else None
        self.entries: Dict[str, bytes] = {}
        self.order: List[str] = []
        # Keep every zip metadata field of the source archive.  This is not
        # cosmetic: EDIUS writes its own archives with flag_bits=2 (deflate
        # "maximum" hint + data descriptor), a real DOS timestamp and a UT
        # extra field, and re-saving a project through a generic zip writer
        # changes all three.  Preserving them byte-for-byte is the only way to
        # stay indistinguishable from a file EDIUS itself produced.
        self.zip_infos: Dict[str, zipfile.ZipInfo] = {}
        self.zip_ut_times: Dict[str, tuple] = {}
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                self.entries[info.filename] = z.read(info.filename)
                self.order.append(info.filename)
                self.zip_infos[info.filename] = info
        for name, times in read_ut_times(data).items():
            self.zip_ut_times[name] = times
        self._check()

    # -- integrity -------------------------------------------------------
    def _check(self) -> None:
        if not any(n.endswith(".ews") for n in self.order):
            raise EzpError("no .ews project file in archive")
        if not any(n.endswith(".epj") for n in self.order):
            raise EzpError("no .epj sequence file in archive")

        for name in self.order:
            if name.endswith((".epj", ".ews")):
                try:
                    parse(self.entries[name])
                except EzpCodecError as e:  # pragma: no cover - corrupt input
                    raise EzpError(f"{name}: {e}") from e

    @property
    def ews_name(self) -> str:
        return next(n for n in self.order if n.endswith(".ews"))

    def sequence_names(self) -> List[str]:
        return [n for n in self.order if n.endswith(".epj")]

    # -- read ------------------------------------------------------------
    def project_settings(self) -> Optional[ProjectSettings]:
        root = parse(self.entries[self.ews_name])[0]
        ps = g(g(root, "ProjectInformations"), "ProjectSettings")
        return _settings_from_body(g(ps, "BODY"))

    def sequences(self) -> List[SequenceRecord]:
        out = []
        for n in self.sequence_names():
            try:
                out.append(read_sequence(self.entries[n]))
            except EzpError:
                continue
        return out

    def media_paths(self) -> Dict[int, str]:
        """Media source id -> file path (from Media/SourceList)."""
        root = parse(self.entries[self.ews_name])[0]
        media = g(root, "Media")
        out: Dict[int, str] = {}
        if media is None:
            return out
        src_list = g(media, "SourceList")
        if src_list is None:
            return out
        for src in src_list.children:
            sid = g(src, "Id")
            fn = g(src, "FileName")
            if fn is None:
                # nested: SrcSetList/SrcSet/SrcList/Src/ImpList/Imp/FileName
                fn = next((x for x in _find_all(src, "FileName")), None)
            if sid is not None and fn is not None and fn.tag == 0x5A:
                # Ids are unsigned: 0x80 means 128.  Reading them as signed
                # produced -128, which no clip ever references.
                out[sid.uint()] = fn.text()
        return out

    # -- write ----------------------------------------------------------
    def save(self, path: Path, *, keep_zip_date: bool = True) -> None:
        """Write the archive in the same zip layout EDIUS itself produces.

        Payload bytes, entry order and per-entry metadata are preserved; only
        the members whose bytes we changed are re-compressed.  See
        :mod:`syncforge.formats.zipwriter` for why the stock ``zipfile`` writer
        is not good enough.
        """
        entries = []
        for name in self.order:
            info = self.zip_infos.get(name)
            if info is None:
                entries.append(ZipEntry(name=name, data=self.entries[name]))
                continue
            entries.append(
                ZipEntry(
                    name=name,
                    data=self.entries[name],
                    date_time=info.date_time if keep_zip_date else (1980, 1, 1, 0, 0, 0),
                    external_attr=info.external_attr,
                    internal_attr=info.internal_attr,
                    create_system=info.create_system,
                    flag_bits=info.flag_bits or 0x0002,
                    ut_times=self.zip_ut_times.get(name),
                )
            )
        Path(path).write_bytes(write_zip(entries))


# ---------------------------------------------------------------------------
# helpers used by the writer


def _clone(node: Node) -> Node:
    return Node(
        tag=node.tag,
        name=node.name,
        value=node.value,
        children=[_clone(c) for c in node.children],
        len_form=node.len_form,
    )


def _reserialize_entry(nodes: List[Node]) -> bytes:
    return serialise(nodes)


def next_free_id(nodes: List[Node]) -> int:
    """First ID safely above every ID used in the tree (never below 2**32,
    because the sample's live IDs are 40-bit heap pointers)."""
    base = _max_id(nodes)
    return max(base, 1 << 32) + 4096
