"""The .ezp container must look exactly like one EDIUS wrote.

EDIUS is strict about the zip it reads: the sample's entries all carry
flag_bits=2, external_attr=0x80000000, create_system=11, a 17-byte UT extra
field in the *local* header and no central-directory extra field, at deflate
level 9. A generic zip writer changes all of that, which is why
syncforge/formats/zipwriter.py exists.
"""
import io
import pathlib
import struct
import sys
import zipfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from syncforge.formats.zipwriter import read_ut_times, read_zip, write_zip  # noqa: E402

SAMPLE = pathlib.Path(__file__).resolve().parents[1] / "samples" / "wedding.ezp"


@pytest.fixture(scope="module")
def raw():
    if not SAMPLE.exists():
        pytest.skip("samples/wedding.ezp not present")
    return SAMPLE.read_bytes()


def test_roundtrip_preserves_every_payload(raw):
    out = write_zip(read_zip(raw))
    a, b = zipfile.ZipFile(io.BytesIO(raw)), zipfile.ZipFile(io.BytesIO(out))
    assert a.namelist() == b.namelist()
    for name in a.namelist():
        assert a.read(name) == b.read(name), name
    assert b.testzip() is None


def test_roundtrip_matches_original_size(raw):
    """Only the 4 large members use a zlib variant we cannot reproduce."""
    out = write_zip(read_zip(raw))
    assert abs(len(out) - len(raw)) < 4096


def test_local_headers_keep_edius_metadata(raw):
    out = write_zip(read_zip(raw))
    z = zipfile.ZipFile(io.BytesIO(out))
    assert {i.flag_bits for i in z.infolist()} == {2}
    assert {i.create_system for i in z.infolist()} == {11}
    assert {i.external_attr for i in z.infolist()} == {0x80000000}

    # the *local* extra field is 17 bytes even though zipfile reports 9
    for info in z.infolist()[:5]:
        off = info.header_offset
        extra_len = int.from_bytes(out[off + 28 : off + 30], "little")
        assert extra_len == 17, info.filename
        name_len = int.from_bytes(out[off + 26 : off + 28], "little")
        extra = out[off + 30 + name_len : off + 30 + name_len + extra_len]
        assert extra[:2] == b"UT"
        assert len(extra) == 17


def test_central_directory_has_no_extra_field(raw):
    out = write_zip(read_zip(raw))
    pos = 0
    count = 0
    while True:
        pos = out.find(b"PK\x01\x02", pos)
        if pos < 0:
            break
        name_len = int.from_bytes(out[pos + 28 : pos + 30], "little")
        extra_len = int.from_bytes(out[pos + 30 : pos + 32], "little")
        assert extra_len == 0
        assert name_len > 0
        count += 1
        pos += 46 + name_len
    assert count == 45


def test_ut_times_are_read_from_the_local_header(raw):
    times = read_ut_times(raw)
    assert len(times) == 45
    # EDIUS stored three distinct-looking values; the first is the mtime
    mtimes = {t[0] for t in times.values()}
    assert len(mtimes) == 1  # all entries saved at the same moment


def test_ezp_save_keeps_the_container_shape(tmp_path, raw):
    from syncforge.formats.ezp import EzpProject

    p = EzpProject(SAMPLE)
    out = tmp_path / "repacked.ezp"
    p.save(out)
    blob = out.read_bytes()
    z = zipfile.ZipFile(io.BytesIO(blob))
    assert z.namelist() == zipfile.ZipFile(io.BytesIO(raw)).namelist()
    assert {i.flag_bits for i in z.infolist()} == {2}
    assert z.testzip() is None


# ---------------------------------------------------------------------------
# identifier width: EDIUS stores Ids and SourceIds with the SAME minimal width
# ---------------------------------------------------------------------------


def test_media_ids_are_read_as_unsigned():
    """0x80 means 128, never -128.

    Reading `Source/Id` as signed made ids 128..255 come back negative, so
    `media_paths()` returned keys no clip ever referenced and every clip
    pointing at the high ids looked dangling.
    """
    import zipfile

    from syncforge.formats.ezp import EzpProject, g
    from syncforge.formats.ezpcodec import parse

    if not SAMPLE.exists():
        pytest.skip("sample missing")
    proj = EzpProject(SAMPLE)
    paths = proj.media_paths()
    assert all(k > 0 for k in paths), [k for k in paths if k <= 0][:5]

    root = parse(proj.entries[proj.ews_name])[0]
    for src in g(g(root, "Media"), "SourceList").children:
        idn = g(src, "Id")
        if idn is not None:
            assert idn.uint() > 0


def test_source_id_width_matches_the_database():
    """A clip's SourceId must be written with the width its Source record uses."""
    import zipfile

    from syncforge.formats.ezp import EzpProject, g
    from syncforge.formats.ezpcodec import parse

    if not SAMPLE.exists():
        pytest.skip("sample missing")
    proj = EzpProject(SAMPLE)
    root = parse(proj.entries[proj.ews_name])[0]
    widths = {}
    for src in g(g(root, "Media"), "SourceList").children:
        idn = g(src, "Id")
        if idn is not None:
            widths[idn.uint()] = len(idn.value)
    # every width must be the minimal one for its value
    for value, width in widths.items():
        assert width == max(1, (value.bit_length() + 7) // 8), (value, width)

    def walk(nodes):
        for n in nodes:
            yield n
            if n.is_container:
                yield from walk(n.children)

    checked = 0
    for name in proj.sequence_names():
        ts = g(parse(proj.entries[name])[0], "TimelineSequence")
        if ts is None:
            continue
        for n in walk([ts]):
            if n.name != "Clip":
                continue
            body = g(n, "BODY")
            sid, sname = g(body, "SourceId"), g(body, "SourceName")
            if sid is None or sname is None or sname.text() == "null":
                continue
            expect = widths.get(sid.uint())
            if expect is not None:
                assert len(sid.value) == expect, (sname.text(), sid.uint())
                checked += 1
    assert checked > 100
