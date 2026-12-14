"""Prove the .ezp node codec is lossless on the real sample."""
import pathlib
import sys
import zipfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from syncforge.formats.ezpcodec import parse, serialise  # noqa: E402

SAMPLE = pathlib.Path(__file__).resolve().parents[1] / "samples" / "wedding.ezp"


@pytest.fixture(scope="module")
def streams():
    if not SAMPLE.exists():
        pytest.skip("samples/wedding.ezp not present")
    with zipfile.ZipFile(SAMPLE) as z:
        return {n: z.read(n) for n in z.namelist() if n.endswith((".epj", ".ews"))}


def test_every_stream_roundtrips_byte_identical(streams):
    for name, data in streams.items():
        assert serialise(parse(data)) == data, name


def test_parse_is_idempotent_after_roundtrip(streams):
    for name, data in streams.items():
        once = serialise(parse(data))
        assert serialise(parse(once)) == once, name


def test_all_nodes_have_a_known_tag(streams):
    from syncforge.formats.ezpcodec import TAG_NAMES

    def walk(nodes, name):
        for n in nodes:
            assert n.tag in TAG_NAMES, f"{name}: unknown tag {n.tag:#04x} on {n.name}"
            if n.is_container:
                walk(n.children, name)

    for name, data in streams.items():
        walk(parse(data), name)


def test_container_widths_are_preserved(streams):
    """Length-field widths are per-node, so a naive re-encode would differ."""
    blob = streams["wedding.ews"]
    roots = parse(blob)
    assert serialise(roots) == blob
    # at least one 1-byte stub container must exist in this file
    assert any(n.is_container and len(n.children) == 0 for n in _walk(roots))


def _walk(nodes):
    for n in nodes:
        yield n
        if n.is_container:
            yield from _walk(n.children)
