"""Readers for effect/transition parameter envelopes in EDIUS project files.

This module deliberately decodes storage, not rendering semantics. EDIUS and
third-party plugins keep their effect settings in plugin-specific parameter
blocks; decoding the outer BILZ/zlib wrapper does not make an effect renderable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import zlib

from .ezpcodec import Node

BILZ_MAGIC = b"BILZ"
DEFAULT_MAX_PARAMETER_BYTES = 16 * 1024 * 1024


class EffectParameterError(ValueError):
    """Malformed, oversized, or truncated EDIUS effect parameter payload."""


def decode_bilz(payload: bytes, *, max_output_bytes: int = DEFAULT_MAX_PARAMETER_BYTES) -> bytes:
    """Decode EDIUS's ``BILZ + uint32 size + zlib stream`` parameter wrapper.

    The size field is checked before decompression and the decompressor is
    output-limited. Non-BILZ payloads are not guessed or transformed; callers
    should keep them opaque as legacy/plugin-specific ``Parameter`` data.
    """
    if not isinstance(payload, bytes):
        raise TypeError("payload must be bytes")
    if max_output_bytes < 0:
        raise ValueError("max_output_bytes must not be negative")
    if not payload.startswith(BILZ_MAGIC):
        raise EffectParameterError("payload does not have the BILZ signature")
    if len(payload) < 9:
        raise EffectParameterError("truncated BILZ header or zlib stream")

    expected = int.from_bytes(payload[4:8], "little", signed=False)
    if expected > max_output_bytes:
        raise EffectParameterError(
            f"declared parameter size {expected} exceeds limit {max_output_bytes}"
        )
    decoder = zlib.decompressobj()
    try:
        decoded = decoder.decompress(payload[8:], max_output_bytes + 1)
        if len(decoded) > max_output_bytes or decoder.unconsumed_tail:
            raise EffectParameterError("BILZ output exceeds the configured size limit")
        decoded += decoder.flush()
    except zlib.error as exc:
        raise EffectParameterError(f"invalid BILZ zlib stream: {exc}") from exc

    if len(decoded) > max_output_bytes:
        raise EffectParameterError("BILZ output exceeds the configured size limit")
    if not decoder.eof:
        raise EffectParameterError("incomplete BILZ zlib stream")
    if decoder.unused_data:
        raise EffectParameterError("unexpected trailing bytes after BILZ zlib stream")
    if len(decoded) != expected:
        raise EffectParameterError(
            f"BILZ size mismatch: header says {expected}, decoded {len(decoded)} bytes"
        )
    return decoded


def node_uint(node: Node | None) -> int | None:
    if node is None or not node.value:
        return None
    return node.uint()


def node_text(node: Node | None) -> str | None:
    if node is None or node.tag not in (0x5A, 0x5C):
        return None
    return node.text()


@dataclass(frozen=True)
class EdiusEffect:
    """A parsed EDIUS effect record with its parameters preserved verbatim."""

    record_name: str
    match_name: str
    enabled: bool | None
    type_code: int | None
    parameter_field: str | None
    stored_parameter_bytes: int
    decoded_parameter_bytes: int
    parameters: bytes = field(repr=False)


def read_effect(node: Node) -> EdiusEffect:
    """Extract a filter/keyer/transition descriptor without interpreting it."""
    body = node.child("BODY")
    match_name = node_text(body.child("MatchName") if body else None) or node.name
    enabled_value = node_uint(body.child("Enabled") if body else None)
    type_code = node_uint(body.child("Type") if body else None)

    compressed = body.child("CompressedParameter") if body else None
    plain = body.child("Parameter") if body else None
    parameter_node = compressed or plain
    if parameter_node is None:
        parameter_bytes = b""
        parameter_field = None
    elif compressed is not None:
        parameter_bytes = decode_bilz(compressed.value)
        parameter_field = "CompressedParameter/BILZ"
    else:
        # Legacy Parameter blobs are plugin-specific. Preserve bytes, do not
        # infer encoding or treat them as XML merely because some start with
        # UTF-16 text.
        parameter_bytes = plain.value
        parameter_field = "Parameter/opaque"

    return EdiusEffect(
        record_name=node.name,
        match_name=match_name,
        enabled=(bool(enabled_value) if enabled_value is not None else None),
        type_code=type_code,
        parameter_field=parameter_field,
        stored_parameter_bytes=(len(parameter_node.value) if parameter_node else 0),
        decoded_parameter_bytes=len(parameter_bytes),
        parameters=parameter_bytes,
    )
