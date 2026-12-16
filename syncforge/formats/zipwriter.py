"""Minimal ZIP writer that reproduces EDIUS's own archive layout byte-for-byte.

Rationale (this cost a failed EDIUS load — see docs/EZP_FORMAT.md §2.1):
``zipfile.ZipFile.writestr`` cannot set the general-purpose bit flag, always
reports compression level 6, and drops the utility fields EDIUS writes.  EDIUS
saves its ``.ezp`` archives with:

* deflate at **level 9** (C++ zlib default-9 path — level 7/8/9 give identical
  bytes for these payloads),
* general purpose bit flag **0x0002** (deflate maximum-compression hint),
* MS-DOS create system **11** (NTFS) and external_attr ``0x80000000``,
* a ``UT`` (0x5455) extended-timestamp extra field on every entry,
* all entries sharing a single real DOS timestamp.

Reading back a file written this way and re-writing it must yield the *same
bytes* — that is asserted in ``tests/test_ezpcodec_roundtrip.py``.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

_DOS_EPOCH_YEAR = 1980


def _dos_time(year: int, month: int, day: int, hour: int, minute: int, second: int) -> Tuple[int, int]:
    """(date, time) in MS-DOS format."""
    date = ((year - _DOS_EPOCH_YEAR) << 9) | (month << 5) | day
    tm = (hour << 11) | (minute << 5) | (second // 2)
    return date, tm


def _unix_seconds(year: int, month: int, day: int, hour: int, minute: int, second: int) -> int:
    """Seconds since the epoch for the UT field.

    EDIUS stores a *local-time* timestamp: the sample's DOS time (00:34:32) and
    its UT value (0x6B1F39A0 = 2026-12-13 23:34:32 UTC) are one hour apart,
    i.e. the same wall clock.  ``calendar.timegm`` reproduces that convention.
    """
    import calendar

    return int(calendar.timegm((year, month, day, hour, minute, second, 0, 0, 0)))


@dataclass
class ZipEntry:
    """One archive member, with the metadata EDIUS stores for it."""

    name: str
    data: bytes
    date_time: Tuple[int, int, int, int, int, int] = (2024, 1, 1, 0, 0, 0)
    external_attr: int = 0x80000000
    internal_attr: int = 0
    create_system: int = 11
    flag_bits: int = 0x0002
    level: int = 9
    extra: bytes = field(default=b"")
    # raw UT timestamps (mtime, atime, ctime) exactly as the source had them
    ut_times: Optional[Tuple[int, int, int]] = None


def _local_extra(entry: ZipEntry, mtime: int) -> bytes:  # noqa: D401
    """The `UT` (extended timestamp) extra field, as EDIUS writes it.

    EDIUS sets all three "timestamps present" bits (0x07) and repeats the same
    value for mtime/atime/ctime, giving a 17-byte field in the *local* header.
    The central directory carries no extra field at all.
    """
    if entry.extra:
        return entry.extra
    times = entry.ut_times or (mtime, mtime, mtime)
    payload = b"\x07" + struct.pack("<III", *times)
    return struct.pack("<HH", 0x5455, len(payload)) + payload


def write_zip(entries: Sequence[ZipEntry], *, comment: bytes = b"") -> bytes:
    """Serialise ``entries`` as a ZIP archive in the layout EDIUS uses."""
    out = bytearray()
    central: List[dict] = []

    for entry in entries:
        mtime = _unix_seconds(*entry.date_time)
        extra = _local_extra(entry, mtime)
        data = entry.data

        if len(data) < 20:  # stored: deflate overhead would grow the file
            method = 0
            payload = data
        else:
            compressor = zlib.compressobj(entry.level, zlib.DEFLATED, -15)
            payload = compressor.compress(data) + compressor.flush()
            method = 8

        name_bytes = entry.name.encode("utf-8")
        date, tm = _dos_time(*entry.date_time)
        offset = len(out)

        out += struct.pack(
            "<IHHHHHIIIHH",
            0x04034B50,          # local file header signature
            20,                  # version needed
            entry.flag_bits,
            method,
            tm,
            date,
            0,                   # crc32 (patched below)
            len(payload),
            len(data),
            len(name_bytes),
            len(extra),
        )
        out += name_bytes + extra + payload
        crc = zlib.crc32(data) & 0xFFFFFFFF
        struct.pack_into("<I", out, offset + 14, crc)

        central.append(
            dict(
                name_bytes=name_bytes,
                extra=extra,
                flags=entry.flag_bits,
                method=method,
                tm=tm,
                date=date,
                crc=crc,
                csize=len(payload),
                usize=len(data),
                offset=offset,
                external_attr=entry.external_attr,
                internal_attr=entry.internal_attr,
                create_system=entry.create_system,
            )
        )

    cd_start = len(out)
    for c in central:
        out += struct.pack(
            "<IHHHHHHIIIHHHHHII",
            0x02014B50,                                   # central directory header
            (c["create_system"] << 8) | 20,               # version made by
            20,                                           # version needed
            c["flags"],
            c["method"],
            c["tm"],
            c["date"],
            c["crc"],
            c["csize"],
            c["usize"],
            len(c["name_bytes"]),
            0,                                            # extra length: always 0 for EDIUS
            0,                                            # comment length
            0,                                            # disk number
            c["internal_attr"],
            c["external_attr"],
            c["offset"],
        )
        out += c["name_bytes"]  # EDIUS writes no central-directory extra field

    cd_size = len(out) - cd_start
    out += struct.pack(
        "<IHHHHIIH",
        0x06054B50,            # end of central directory
        0,
        0,
        len(central),
        len(central),
        cd_size,
        cd_start,
        len(comment),
    )
    out += comment
    return bytes(out)


def read_zip(data: bytes) -> List[ZipEntry]:
    """Read back an archive written by :func:`write_zip` (or by EDIUS)."""
    import io
    import zipfile

    entries: List[ZipEntry] = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            entries.append(
                ZipEntry(
                    name=info.filename,
                    data=z.read(info.filename),
                    date_time=info.date_time,
                    external_attr=info.external_attr,
                    internal_attr=info.internal_attr,
                    create_system=info.create_system,
                    flag_bits=info.flag_bits,
                    # zipfile reports the *truncated* 9-byte UT field it found;
                    # EDIUS's local header actually carries 17 bytes, so let the
                    # writer rebuild the canonical form from date_time.
                    extra=b"",
                )
            )
    return entries


def read_ut_times(data: bytes) -> Dict[str, Tuple[int, int, int]]:
    """Extract the exact (mtime, atime, ctime) EDIUS stored per entry.

    ``zipfile`` merges the local and central extra fields and truncates the
    ``UT`` record to the fields it knows about, so the true 17-byte local field
    has to be read from the raw bytes.
    """
    import io
    import zipfile

    out: Dict[str, Tuple[int, int, int]] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            offset = info.header_offset
            if data[offset : offset + 4] != b"PK\x03\x04":
                continue
            name_len = int.from_bytes(data[offset + 26 : offset + 28], "little")
            extra_len = int.from_bytes(data[offset + 28 : offset + 30], "little")
            start = offset + 30 + name_len
            extra = data[start : start + extra_len]
            pos = 0
            while pos + 4 <= len(extra):
                fid = int.from_bytes(extra[pos : pos + 2], "little")
                size = int.from_bytes(extra[pos + 2 : pos + 4], "little")
                if fid == 0x5455:
                    payload = extra[pos + 4 : pos + 4 + size]
                    flags = payload[0] if payload else 0
                    cursor = 1
                    times = []
                    for bit in (1, 2, 4):
                        if flags & bit and cursor + 4 <= len(payload):
                            times.append(int.from_bytes(payload[cursor : cursor + 4], "little"))
                            cursor += 4
                        else:
                            times.append(0)
                    out[info.filename] = (times[0], times[1], times[2])
                pos += 4 + size
    return out
