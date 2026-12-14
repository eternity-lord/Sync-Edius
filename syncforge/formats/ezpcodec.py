"""
Low-level codec for the EDIUS project container.

Format (reverse-engineered from samples/wedding.ezp, EDIUS 9.00 build 20210317):

  * .ezp is a ZIP archive (deflate) containing:
        <GUID>.epj  ... one per sequence (binary, "EdiusSequenceFile")
        <NAME>.ews ... project file (binary, "EdiusProjectFile")
        MaterialInfo.xml ... UTF-8 XML of media paths
  * the binary files are a tree of typed nodes:

        tag:u8  nameLen:len  name:ascii  then per tag:
            0x80  object   bodyLen:len  <child nodes...>
            0xC0  list     bodyLen:len  <child nodes...>
            0x78  blob     valLen:len   <raw bytes>
            0x5A  string   valLen:len   <utf-8 bytes>
            0x5C  string0  valLen:len   <raw bytes>
            0x68  float32  valLen:len   <ieee754 le>
            0x70  int64    valLen:len   <two's complement le>
            0x00  guid     valLen:len   <16 raw bytes, stored as .NET GUID layout>

  * len encoding: values < 0x80 are a single byte; otherwise up to 4 little
    endian 7-bit groups each with the high bit set, terminated by 0x00.
    (Containers always use the long form: `80|b0 80|b1 80|b2 80|b3 00`.)

This module only parses / serialises; it makes no assumptions about meaning.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import List, Optional

TAG_OBJECT = 0x80
TAG_LIST = 0xC0
TAG_BLOB = 0x78
TAG_STRING = 0x5A
TAG_STRING0 = 0x5C
TAG_FLOAT32 = 0x68
TAG_INT64 = 0x70
TAG_GUID = 0x00

TAG_NAMES = {
    TAG_OBJECT: "object", TAG_LIST: "list", TAG_BLOB: "blob", TAG_STRING: "string",
    TAG_STRING0: "string0", TAG_FLOAT32: "f32", TAG_INT64: "int64", TAG_GUID: "guid",
}
NAME_TAGS = {v: k for k, v in TAG_NAMES.items()}


class EzpCodecError(ValueError):
    pass


@dataclass
class Node:
    tag: int
    name: str
    value: bytes = b""
    children: List["Node"] = field(default_factory=list)
    #: 1 or 5 -- how many bytes the container body length occupied on disk.
    #: EDIUS normally uses the fixed 5-byte form, but "stub" reference objects
    #: (a Track/Buddy/VideoMixer that carries only ID+CLASS) use the compact
    #: form.  Preserving the flag makes the round-trip byte exact.
    len_form: int = 5

    # --- convenience -----------------------------------------------------
    @property
    def kind(self) -> str:
        return TAG_NAMES[self.tag]

    @property
    def is_container(self) -> bool:
        return self.tag in (TAG_OBJECT, TAG_LIST)

    def child(self, name: str) -> Optional["Node"]:
        for c in self.children:
            if c.name == name:
                return c
        return None

    def children_named(self, name: str) -> List["Node"]:
        return [c for c in self.children if c.name == name]

    def text(self) -> str:
        """UTF-8 text for TAG_STRING; TAG_STRING0 holds a fixed 1-byte name
        field (EDIUS writes a character code, not text) so we expose it as the
        raw single character."""
        if self.tag == TAG_STRING:
            return self.value.decode("utf-8", "replace")
        if self.tag == TAG_STRING0:
            return self.value.decode("latin-1", "replace")
        raise EzpCodecError(f"{self.name}: not a string node")

    def uint(self) -> int:
        """Little-endian unsigned integer of the stored width (blobs)."""
        if not self.value:
            return 0
        return int.from_bytes(self.value, "little", signed=False)

    def sint(self) -> int:
        if not self.value:
            return 0
        return int.from_bytes(self.value, "little", signed=True)

    def guid(self) -> str:
        import uuid
        return str(uuid.UUID(bytes_le=self.value))

    # --- mutation helpers -------------------------------------------------
    def set_text(self, text: str) -> None:
        self.tag = TAG_STRING
        self.value = text.encode("utf-8")

    def set_uint(self, v: int, width: int) -> None:
        # EDIUS type-tags its integers: `SourceId`, `FileSize`, `Source/Id`,
        # `Number` and `ID` are TAG_INT64 (0x70) in the template while the
        # lengths and positions are TAG_BLOB (0x78).  Overwriting the tag on a
        # cloned template node produced records the reader rejects
        # ("user buffer is not valid", 0x800706f8), so keep whichever integer
        # tag the node already carries.
        if self.tag not in (TAG_INT64, TAG_BLOB):
            self.tag = TAG_BLOB
        self.value = int(v).to_bytes(width, "little", signed=False)

    def set_sint(self, v: int, width: int) -> None:
        if self.tag not in (TAG_INT64, TAG_BLOB):
            self.tag = TAG_BLOB
        self.value = int(v).to_bytes(width, "little", signed=True)

    def set_guid(self, text: str) -> None:
        import uuid
        self.tag = TAG_GUID
        self.value = uuid.UUID(text).bytes_le

    def add(self, node: "Node") -> "Node":
        self.children.append(node)
        return node

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        if self.is_container:
            return f"<{self.kind} {self.name!r} n={len(self.children)}>"
        return f"<{self.kind} {self.name!r} {self.value[:16].hex()}>"


def _read_len(buf: bytes, i: int) -> (int, int):
    """LEB128: 7 bits per byte, bit 7 set means 'another byte follows'."""
    n = 0
    shift = 0
    while True:
        if i >= len(buf):
            raise EzpCodecError("truncated length field")
        c = buf[i]
        i += 1
        n |= (c & 0x7F) << shift
        if not (c & 0x80):
            return n, i
        shift += 7
        if shift > 56:
            raise EzpCodecError(f"length field too long at {i}")


def _write_len(n: int, long_form: bool = False) -> bytes:
    """LEB128, with one quirk: EDIUS writes *every* container body length in a
    fixed 5-byte form (4 continuation groups + 0x00) because it back-patches
    those fields.  Scalar value lengths use the compact form."""
    if long_form:
        out = bytearray()
        for _ in range(4):
            out.append((n & 0x7F) | 0x80)
            n >>= 7
        out.append(0)
        return bytes(out)
    if n < 0x80:
        return bytes([n])
    out = bytearray()
    while True:
        c = n & 0x7F
        n >>= 7
        if n:
            out.append(c | 0x80)
        else:
            out.append(c)
            break
    return bytes(out)


def _read_name(buf: bytes, i: int) -> (str, int):
    ln, i = _read_len(buf, i)
    if ln > 0x200:
        raise EzpCodecError(f"implausible name length {ln} at {i}")
    raw = buf[i:i + ln]
    return raw.decode("utf-8", "replace"), i + ln


def parse(buf: bytes) -> List[Node]:
    """Parse a whole .ews / .epj file into a list of root nodes."""
    roots: List[Node] = []
    i = 0
    n = len(buf)
    while i < n:
        node, i = _parse_node(buf, i)
        roots.append(node)
    return roots


def _parse_node(buf: bytes, i: int) -> (Node, int):
    if i >= len(buf):
        raise EzpCodecError("unexpected end of data")
    tag = buf[i]
    if tag not in TAG_NAMES:
        raise EzpCodecError(f"unknown tag 0x{tag:02x} at offset {i}")
    i += 1
    name, i = _read_name(buf, i)
    len_start = i
    ln, i = _read_len(buf, i)
    len_width = i - len_start
    end = i + ln
    if end > len(buf):
        raise EzpCodecError(f"node {name!r} overruns buffer ({end} > {len(buf)})")
    node = Node(tag=tag, name=name, len_form=5 if len_width > 2 else 1)
    if tag in (TAG_OBJECT, TAG_LIST):
        while i < end:
            child, i = _parse_node(buf, i)
            node.children.append(child)
        if i != end:
            raise EzpCodecError(f"container {name!r} length mismatch")
    else:
        node.value = bytes(buf[i:end])
        i = end
    return node, i


def serialise(nodes: List[Node]) -> bytes:
    """Serialise back to bytes.

    Container body lengths are always written in the fixed 5-byte form
    (4 continuation groups + 0x00) because EDIUS back-patches them; scalar
    value lengths use the compact LEB128 form.  Verified by byte-identical
    round-trip of all 44 sample streams in samples/wedding.ezp.
    """
    out = bytearray()
    for nd in nodes:
        _serialise_node(nd, out)
    return bytes(out)


def _serialise_node(nd: Node, out: bytearray) -> None:
    out.append(nd.tag)
    name = nd.name.encode("utf-8")
    out += _write_len(len(name))
    out += name
    if nd.is_container:
        body = bytearray()
        for c in nd.children:
            _serialise_node(c, body)
        out += _write_len(len(body), long_form=(nd.len_form == 5))
        out += body
    else:
        out += _write_len(len(nd.value))
        out += nd.value


# --------------------------------------------------------------------------
# helpers to build nodes

def obj(name: str, *children: Node) -> Node:
    return Node(TAG_OBJECT, name, b"", list(children))


def lst(name: str, *children: Node) -> Node:
    return Node(TAG_LIST, name, b"", list(children))


def blob(name: str, data: bytes) -> Node:
    return Node(TAG_BLOB, name, data)


def uint_blob(name: str, v: int, width: int) -> Node:
    return Node(TAG_BLOB, name, int(v).to_bytes(width, "little", signed=False))


def s_blob(name: str, v: int, width: int) -> Node:
    return Node(TAG_BLOB, name, int(v).to_bytes(width, "little", signed=True))


def string(name: str, text: str) -> Node:
    return Node(TAG_STRING, name, text.encode("utf-8"))


def string0(name: str, data: bytes = b"") -> Node:
    return Node(TAG_STRING0, name, data)


def f32(name: str, v: float) -> Node:
    return Node(TAG_FLOAT32, name, struct.pack("<f", v))


def i64(name: str, v: int) -> Node:
    return Node(TAG_INT64, name, int(v).to_bytes(8, "little", signed=True))


def guid(name: str, text: str) -> Node:
    import uuid
    return Node(TAG_GUID, name, uuid.UUID(text).bytes_le)


def random_guid() -> str:
    import uuid
    return str(uuid.uuid4())
