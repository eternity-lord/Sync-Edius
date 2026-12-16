import zlib

import pytest

from syncforge.formats.edifx import EffectParameterError, decode_bilz, read_effect
from syncforge.formats.ezpcodec import blob, obj, string
from tools.ezp_inventory import inspect_project


def make_bilz(data: bytes) -> bytes:
    return b"BILZ" + len(data).to_bytes(4, "little") + zlib.compress(data)


def test_decode_bilz_parameter_roundtrip():
    value = b"\x00\x01plugin test parameters\x00\xfe" * 50
    assert decode_bilz(make_bilz(value)) == value
    assert decode_bilz(make_bilz(b"")) == b""


def test_decode_bilz_rejects_malformed_and_oversized_payloads():
    with pytest.raises(EffectParameterError, match="truncated"):
        decode_bilz(b"BILZ")
    payload = b"BILZ" + (100).to_bytes(4, "little") + zlib.compress(b"x" * 100)
    with pytest.raises(EffectParameterError, match="exceeds"):
        decode_bilz(payload, max_output_bytes=20)
    mismatch = b"BILZ" + (99).to_bytes(4, "little") + zlib.compress(b"tiny")
    with pytest.raises(EffectParameterError, match="size mismatch"):
        decode_bilz(mismatch)


def test_read_effect_keeps_plugin_name_and_decoded_payload():
    payload = b"opaque effect params"
    body = obj("BODY")
    body.add(blob("Enabled", b"\x01"))
    body.add(blob("Type", b"\x01"))
    body.add(string("MatchName", "Canopus Example Filter"))
    body.add(blob("CompressedParameter", make_bilz(payload)))
    node = obj("Filter")
    node.add(body)

    effect = read_effect(node)
    assert effect.match_name == "Canopus Example Filter"
    assert effect.enabled is True
    assert effect.type_code == 1
    assert effect.parameters == payload
    assert effect.parameter_field == "CompressedParameter/BILZ"


def test_inventory_reads_reference_project_without_media_paths():
    report = inspect_project("samples/wedding.ezp")
    assert report["project"] == "wedding.ezp"
    assert report["sequences"]
    assert all("filters" in seq and "transitions" in seq for seq in report["sequences"])
    assert all("parameter_errors" in seq for seq in report["sequences"])
    assert all(not seq["parameter_errors"] for seq in report["sequences"])
    assert any(seq["bilz_decoded_bytes"] > 0 for seq in report["sequences"])
    # Inventory intentionally reports effect labels/counts, never local paths.
    assert "media_paths" not in report
    assert any(seq["filters"] for seq in report["sequences"])
