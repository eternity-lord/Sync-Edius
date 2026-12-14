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
