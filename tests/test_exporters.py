"""Export self-tests: EDIUS .ezp, AAF, and per-track CMX 3600 EDL."""
import pathlib
import sys
import zipfile
from fractions import Fraction

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from syncforge.exporters.edl import export_edl, validate_edl  # noqa: E402
from syncforge.formats.ezp import EzpProject, g  # noqa: E402
from syncforge.formats.ezpcodec import parse  # noqa: E402
from syncforge.timeline_model import (  # noqa: E402
    SourceMedia,
    TimelineClip,
    TimelineDoc,
    build_selftest_doc,
    frames_to_timecode,
)

Q14 = 16384


# ---------------------------------------------------------------------------
# timeline model / timecode
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fps,drop,frames,want",
    [
        (Fraction(25), False, 0, "00:00:00:00"),
        (Fraction(25), False, 25 * 3661, "01:01:01:00"),
        (Fraction(60000, 1001), True, 0, "00:00:00;00"),
        (Fraction(60000, 1001), True, 60, "00:00:01;00"),
        (Fraction(30000, 1001), True, 1800, "00:01:00;02"),
        (Fraction(30000, 1001), True, 17982, "00:10:00;00"),
    ],
)
def test_timecode_known_values(fps, drop, frames, want):
    assert frames_to_timecode(frames, fps, drop) == want


def test_selftest_doc_is_valid_and_has_known_offsets():
    doc = build_selftest_doc()
    assert doc.validate() == []
    v1 = doc.tracks[0]
    assert [c.start_frame for c in v1.clips] == sorted(c.start_frame for c in v1.clips)
    # drop the first two seconds of V1 to leave a 3 s gap before clip B
    assert [c.duration for c in v1.clips] == [120, 120, 120]
    assert v1.clips[1].start_frame - v1.clips[0].end_frame() == 180  # 3 s at 59.94


def test_overlap_is_rejected():
    fps = Fraction(25)
    m = SourceMedia(path="C:/a.mp4", name="a.mp4", duration_frames=1000, fps=fps)
    doc = TimelineDoc(fps=fps)
    t = doc.add_track("V1", "video")
    t.clips.append(TimelineClip(media=m, start_frame=0, duration=100))
    t.clips.append(TimelineClip(media=m, start_frame=50, duration=100))
    assert any("overlap" in p for p in doc.validate())


# ---------------------------------------------------------------------------
# EDL
# ---------------------------------------------------------------------------


def test_edl_files_and_structure(tmp_path):
    doc = build_selftest_doc()
    files = export_edl(doc, tmp_path)
    names = {p.name for p in files}
    assert "syncforge_vV1.edl" in names and "syncforge_aA1.edl" in names
    assert "syncforge_index.txt" in names

    text = (tmp_path / "syncforge_vV1.edl").read_text()
    assert "FCM: DROP FRAME" in text
    assert "00:00:00;00 00:00:02;00" in text  # clip A on the timeline
    assert "00:00:05;00 00:00:07;00" in text  # clip B, after the 3 s gap
    assert "00:00:10;00 00:00:12;00" in text  # clip C
    for line in text.splitlines():
        if line[:1].isdigit():
            assert len(line.split()) >= 8


def test_edl_validate_detects_bad_record():
    fps = Fraction(25)
    problems = validate_edl("TITLE: x\n001  A  V  C  00:00:00:00 00:00:01:00\n", fps)
    assert problems
    good = (
        "TITLE: t\nFCM: NON-DROP FRAME\n\n"
        "001  A  V  C  00:00:00:00 00:00:01:00 00:00:00:00 00:00:01:00\n"
    )
    assert validate_edl(good, fps) == []


def test_edl_non_drop_frame_uses_colons(tmp_path):
    doc = build_selftest_doc(fps=Fraction(25))
    export_edl(doc, tmp_path)
    text = (tmp_path / "syncforge_vV1.edl").read_text()
    assert ":" in text and ";" not in text.split("TITLE")[1].split("\n")[0]


# ---------------------------------------------------------------------------
# EZP
# ---------------------------------------------------------------------------

pytest.importorskip("aaf2")


def test_ezp_written_then_read_back_with_positions(tmp_path):
    """The central guarantee: positions and gaps survive a write/read cycle."""
    from syncforge.exporters.ezp import export_ezp

    doc = build_selftest_doc()
    out = tmp_path / "selftest.ezp"
    report = export_ezp(doc, out)
    assert out.exists() and out.stat().st_size > 1000
    assert (tmp_path / "selftest.ezp.report.txt").exists()

    with zipfile.ZipFile(out) as z:
        assert z.namelist(), "empty archive"
        for name in z.namelist():
            if name.endswith((".epj", ".ews")):
                parse(z.read(name))  # must not raise

    proj = EzpProject(out)
    seq = None
    for name in proj.sequence_names():
        root = parse(proj.entries[name])[0]
        ts = g(root, "TimelineSequence")
        if ts is None:
            continue
        settings = g(g(ts, "TimelineSequenceSettings"), "BODY")
        nm = g(settings, "Name") if settings is not None else None
        if nm is not None and nm.text() == "SyncForge Self Test":
            seq = ts
            break
    assert seq is not None, "exported sequence not found"

    found = {}
    for tl in g(seq, "AllTracks").children:
        t = g(tl, "Type")
        if t is None or t.uint() not in (0, 2):
            continue
        for tr in g(tl, "List").children:
            body = g(tr, "BODY")
            if body is None:
                continue
            clips = g(body, "ClipList")
            name = g(body, "Name")
            if clips is None or name is None or not clips.children:
                continue
            items = []
            for c in clips.children:
                b = g(c, "BODY")
                mp = g(b, "Video") or g(b, "Audio")
                start = int.from_bytes(g(mp, "Start").value, "little") / Q14
                end = int.from_bytes(g(mp, "End").value, "little") / Q14
                items.append((g(b, "SourceName").text(), start, end))
            found[name.text()] = items

    v1 = found["V1"]
    # 00:00:00:00, 00:00:05:00, 00:00:10:00 expressed in drop-frame frames
    assert [i[1] for i in v1] == [0, 300, 600]
    assert [i[2] - i[1] for i in v1] == [120, 120, 120]
    # gaps must survive: 3 s each at 59.94 = 180 frames
    assert v1[1][1] - v1[0][2] == 180
    assert v1[2][1] - v1[1][2] == 180


def test_ezp_media_database_lists_real_files(tmp_path):
    from syncforge.exporters.ezp import export_ezp

    doc = build_selftest_doc()
    out = tmp_path / "m.ezp"
    export_ezp(doc, out)
    proj = EzpProject(out)
    paths = list(proj.media_paths().values())
    assert any(p.endswith("CAM_A.mp4") for p in paths), paths[:5]
    assert any(p.endswith("CAM_B.mp4") for p in paths)


def test_ezp_reports_assumptions(tmp_path):
    from syncforge.exporters.ezp import export_ezp

    doc = build_selftest_doc()
    report = export_ezp(doc, tmp_path / "r.ezp")
    assert report.assumptions
    assert report.verified
    assert "Assumptions used" in report.text()


# ---------------------------------------------------------------------------
# AAF
# ---------------------------------------------------------------------------


def test_aaf_roundtrip(tmp_path):
    from syncforge.exporters.aaf import export_aaf, verify_aaf

    doc = build_selftest_doc()
    path = tmp_path / "st.aaf"
    export_aaf(doc, path)
    assert path.stat().st_size > 10000
    verify_aaf(path, doc)  # asserts internally


def test_ezp_does_not_leak_template_content(tmp_path):
    """The export must not ship the template author's media, paths or sequences."""
    from syncforge.exporters.ezp import export_ezp

    doc = build_selftest_doc()
    out = tmp_path / "leak.ezp"
    export_ezp(doc, out)

    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        # exactly one sequence, one project file, one manifest
        assert sum(n.endswith(".epj") for n in names) == 1
        assert sum(n.endswith(".ews") for n in names) == 1
        blob = b"".join(z.read(n) for n in names)

    # no path from the template's private library survives anywhere
    assert "فضلی".encode("utf-8") not in blob
    assert b"MVI_7011" not in blob
    assert b"DJI_2026" not in blob

    proj = EzpProject(out)
    paths = list(proj.media_paths().values())
    assert len(paths) == 2, paths
    assert all("SyncForgeSample" in p for p in paths), paths


def test_ezp_all_clip_source_ids_resolve(tmp_path):
    from syncforge.exporters.ezp import export_ezp
    from syncforge.formats.ezpcodec import parse

    doc = build_selftest_doc()
    out = tmp_path / "refs.ezp"
    export_ezp(doc, out)

    proj = EzpProject(out)
    valid = set(proj.media_paths())
    root = parse(proj.entries[proj.ews_name])[0]
    epj = proj.sequence_names()[0]
    tree = parse(proj.entries[epj])[0]

    def walk(nodes):
        for n in nodes:
            yield n
            if n.is_container:
                yield from walk(n.children)

    seen = 0
    for n in walk([g(tree, "TimelineSequence")]):
        if n.name != "Clip":
            continue
        body = g(n, "BODY")
        sid, sname = g(body, "SourceId"), g(body, "SourceName")
        if sid is None or sname is None or sname.text() == "null":
            continue
        seen += 1
        assert sid.uint() in valid, f"{sname.text()} -> missing source {sid.uint()}"
    assert seen == 4


def test_export_is_byte_deterministic(tmp_path):
    """Same timeline twice -> same bytes, so users can diff/inspect exports."""
    from syncforge.exporters.ezp import export_ezp

    doc = build_selftest_doc()
    a, b = tmp_path / "a.ezp", tmp_path / "b.ezp"
    export_ezp(doc, a)
    export_ezp(doc, b)
    with zipfile.ZipFile(a) as za, zipfile.ZipFile(b) as zb:
        assert za.namelist() == zb.namelist()
        for n in za.namelist():
            if not n.endswith(".xml"):
                assert za.read(n) == zb.read(n), n


def _read_ezp_positions(path):
    """track name -> [(source name, start frame float, end frame float)]"""
    from syncforge.formats.ezpcodec import parse

    proj = EzpProject(path)
    out = {}

    def walk(nodes):
        for n in nodes:
            yield n
            if n.is_container:
                yield from walk(n.children)

    for name in proj.sequence_names():
        tree = parse(proj.entries[name])[0]
        ts = g(tree, "TimelineSequence")
        if ts is None:
            continue
        for tl in g(ts, "AllTracks").children:
            kind = g(tl, "Type")
            if kind is None or kind.uint() not in (0, 2):
                continue
            for tr in g(tl, "List").children:
                body = g(tr, "BODY")
                clips = g(body, "ClipList") if body is not None else None
                tname = g(body, "Name") if body is not None else None
                if clips is None or tname is None or not clips.children:
                    continue
                items = []
                for c in clips.children:
                    b = g(c, "BODY")
                    mp = g(b, "Video") or g(b, "Audio")
                    items.append(
                        (
                            g(b, "SourceName").text(),
                            int.from_bytes(g(mp, "Start").value, "little") / Q14,
                            int.from_bytes(g(mp, "End").value, "little") / Q14,
                        )
                    )
                out[tname.text()] = items
    return out


def test_ezp_more_tracks_than_template(tmp_path):
    """The real use case: more cameras than the template happens to have."""
    from syncforge.exporters.ezp import export_ezp

    fps = Fraction(60000, 1001)
    doc = TimelineDoc(name="ManyCams", fps=fps)
    for i in range(1, 7):  # template only has 3 video tracks
        media = SourceMedia(
            path=rf"C:\media\CAM{i}.mp4", name=f"CAM{i}.mp4", duration_frames=20000, fps=fps, size=1000 * i
        )
        tr = doc.add_track(f"V{i}", "video")
        tr.clips.append(TimelineClip(media=media, start_frame=i * 100, in_frame=50, duration=300))
    for i in range(1, 4):
        media = SourceMedia(
            path=rf"C:\media\MIX{i}.wav", name=f"MIX{i}.wav", duration_frames=20000, fps=fps, size=500 * i
        )
        tr = doc.add_track(f"A{i}", "audio")
        tr.clips.append(TimelineClip(media=media, start_frame=0, duration=2000, audio_only=True))

    assert doc.validate() == []
    out = tmp_path / "many.ezp"
    export_ezp(doc, out)

    got = _read_ezp_positions(out)
    assert len(got) == 9
    for i in range(1, 7):
        assert got[f"V{i}"] == [(f"CAM{i}.mp4", 100.0 * i, 100.0 * i + 300)]
    for i in range(1, 4):
        assert got[f"A{i}"] == [(f"MIX{i}.wav", 0.0, 2000.0)]


def test_ezp_two_hour_timeline_exceeds_32bit(tmp_path):
    """2 h at 59.94 = 431 568 frames; Q14 pushes it past 32 bits (5 bytes)."""
    from syncforge.exporters.ezp import export_ezp

    fps = Fraction(60000, 1001)
    two_hours = int(2 * 3600 * (60000 / 1001))
    assert (two_hours << 14) >> 32  # precondition: really needs 5 bytes

    doc = TimelineDoc(name="TwoHours", fps=fps)
    media = SourceMedia(
        path=r"C:\media\LONG.mp4", name="LONG.mp4", duration_frames=two_hours + 1000, fps=fps, size=999
    )
    tr = doc.add_track("V1", "video")
    tr.clips.append(TimelineClip(media=media, start_frame=0, duration=600))
    tr.clips.append(TimelineClip(media=media, start_frame=two_hours - 600, duration=600))

    out = tmp_path / "2h.ezp"
    report = export_ezp(doc, out)
    got = _read_ezp_positions(out)
    assert got["V1"][1][1] == two_hours - 600
    assert got["V1"][1][2] == two_hours
    # widening a field must be disclosed, never silent
    assert any("widened" in a for a in report.assumptions)


def test_ezp_24fps_project(tmp_path):
    """A non-59.94 project must round-trip at its own frame rate."""
    from syncforge.exporters.ezp import export_ezp

    fps = Fraction(25)
    doc = TimelineDoc(name="Pal25", fps=fps, sample_rate=48000)
    media = SourceMedia(path=r"C:\m\PAL.mp4", name="PAL.mp4", duration_frames=5000, fps=fps, size=42)
    tr = doc.add_track("V1", "video")
    tr.clips.append(TimelineClip(media=media, start_frame=0, in_frame=100, duration=25))
    tr.clips.append(TimelineClip(media=media, start_frame=100, in_frame=200, duration=25))
    out = tmp_path / "pal.ezp"
    export_ezp(doc, out)
    got = _read_ezp_positions(out)
    assert got["V1"] == [("PAL.mp4", 0.0, 25.0), ("PAL.mp4", 100.0, 125.0)]


def test_ezp_persian_paths_and_names(tmp_path):
    """Windows media paths and sequence names are frequently non-ASCII."""
    from syncforge.exporters.ezp import export_ezp

    fps = Fraction(60000, 1001)
    path = "E:\\محمد امین فضلی\\کلیپ ۱.mp4"
    doc = TimelineDoc(name="فارسی تست", fps=fps)
    media = SourceMedia(path=path, name="کلیپ ۱.mp4", duration_frames=5000, fps=fps, size=1234)
    tr = doc.add_track("V1", "video")
    tr.clips.append(TimelineClip(media=media, start_frame=0, in_frame=10, duration=100))

    out = tmp_path / "fa.ezp"
    export_ezp(doc, out)

    proj = EzpProject(out)
    assert list(proj.media_paths().values()) == [path]
    assert [s.name for s in proj.sequences()] == ["فارسی تست"]
    assert "کلیپ ۱.mp4".encode() in proj.entries[proj.ews_name]


def test_make_selftest_with_real_media(tmp_path):
    """--media-a/--dur-a must map clips to the right files, not re-map twice."""
    import subprocess
    import sys

    root = pathlib.Path(__file__).resolve().parents[1]
    out = tmp_path / "cli"
    proc = subprocess.run(
        [
            sys.executable,
            str(root / "tools" / "make_selftest.py"),
            str(out),
            "--media-a", r"D:\media\my A.mp4", "--dur-a", "4000",
            "--media-b", r"D:\media\my B.mp4", "--dur-b", "4000",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr

    got = _read_ezp_positions(out / "selftest.ezp")
    assert [n for n, _, _ in got["V1"]] == ["my A.mp4", "my B.mp4", "my A.mp4"]
    assert [n for n, _, _ in got["A1"]] == ["my A.mp4"]


# ---------------------------------------------------------------------------
# referential integrity: EDIUS "recovers" a project with dangling references
# instead of opening it, so these must stay zero
# ---------------------------------------------------------------------------


def _all_references(path):
    """(dangling SourceIds, dangling sequence GUIDs) in a written .ezp."""
    from syncforge.formats.ezpcodec import parse

    proj = EzpProject(path)
    root = parse(proj.entries[proj.ews_name])[0]
    valid = set(proj.media_paths())

    def walk(nodes):
        for n in nodes:
            yield n
            if n.is_container:
                yield from walk(n.children)

    epjs = {n[:-4].lower() for n in proj.sequence_names()}

    bad_sources = 0
    for name in proj.sequence_names():
        tree = parse(proj.entries[name])[0]
        ts = g(tree, "TimelineSequence")
        if ts is None:
            continue
        for n in walk([ts]):
            if n.name != "Clip":
                continue
            body = g(n, "BODY")
            sid, sname = g(body, "SourceId"), g(body, "SourceName")
            if sid is None or sname is None or sname.text() == "null":
                continue
            if sid.uint() not in valid:
                bad_sources += 1

    bad_guids = set()
    for n in walk([root]):
        if n.is_container or len(n.value) != 16:
            continue
        if n.name not in ("CurrentSequence", "ActiveTimelineSequenceGUID"):
            continue
        try:
            guid = n.guid()
        except ValueError:
            continue
        if guid.startswith("00000000") or guid in epjs:
            continue
        bad_guids.add((n.name, guid))

    seq_list = g(g(root, "Timeline"), "SequenceList")
    if seq_list is not None:
        for c in seq_list.children:
            try:
                guid = c.guid()
            except ValueError:
                continue
            if guid not in epjs:
                bad_guids.add(("SequenceList", guid))
    return bad_sources, bad_guids


def test_full_export_has_no_dangling_references(tmp_path):
    """The bug that made EDIUS reject the full export: GUI state left over."""
    from syncforge.exporters.ezp import export_ezp

    out = tmp_path / "full.ezp"
    export_ezp(build_selftest_doc(), out)
    bad_sources, bad_guids = _all_references(out)
    assert bad_sources == 0
    assert bad_guids == set()


def test_full_export_clears_the_mirrored_gui_bin(tmp_path):
    """GraphicalUserInterface/BinWindow mirrors the bin; it must be emptied too."""
    from syncforge.exporters.ezp import export_ezp
    from syncforge.formats.ezpcodec import parse

    out = tmp_path / "gui.ezp"
    export_ezp(build_selftest_doc(), out)
    proj = EzpProject(out)
    root = parse(proj.entries[proj.ews_name])[0]

    def walk(nodes):
        for n in nodes:
            yield n
            if n.is_container:
                yield from walk(n.children)

    bw = g(g(g(root, "GraphicalUserInterface"), "BinWindowInformations"), "BinWindow")
    assert bw is not None
    mirrored = 0
    for n in walk([bw]):
        if n.name == "ClipList":
            mirrored += len(n.children)
    assert mirrored == 0

    # the real bin is empty as well
    real = 0
    for n in walk([g(root, "Bin")]):
        if n.name == "ClipList":
            real += len(n.children)
    assert real == 0


def test_conservative_mode_keeps_template_and_resolves_media(tmp_path):
    """Conservative keeps the template intact but must register its media.

    Shipping the conservative file with SourceIds that were never added to the
    media database is what made EDIUS report "recovered the file as far as
    possible" rather than opening it.
    """
    from syncforge.exporters.ezp import export_ezp

    out = tmp_path / "cons.ezp"
    report = export_ezp(build_selftest_doc(), out, conservative=True)

    with zipfile.ZipFile(out) as z:
        assert len(z.namelist()) == 45  # template untouched

    bad_sources, _ = _all_references(out)
    assert bad_sources == 0
    assert any("appended" in v for v in report.verified)

    proj = EzpProject(out)
    paths = list(proj.media_paths().values())
    # template media still listed *and* ours added
    assert any("SyncForgeSample" in p for p in paths)
    assert len(paths) > 2
