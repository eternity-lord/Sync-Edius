#!/usr/bin/env python3
"""Inspect EDIUS projects for timeline and effect features (no media paths)."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from syncforge.formats.ezp import EzpProject, g, read_sequence  # noqa: E402
from syncforge.formats.ezpcodec import parse  # noqa: E402
from syncforge.formats.edifx import EffectParameterError, read_effect  # noqa: E402

TRACK_LABELS = {0: "video", 1: "title", 2: "audio", 3: "unknown-3",
                4: "transition", 5: "unknown-5", 6: "empty-6", 7: "empty-7"}
PROCESSING_NODE_NAMES = {
    "AudioVolume", "AudioPan", "Opacity", "StandardAudioLevel",
    "EnableVideoFilter", "ColorSpaceConversion", "ColorDesc",
    "Deinterlace", "FieldInterpolation", "FreezeFrame", "Speed", "Layout",
}


def _walk(node):
    yield node
    if node.is_container:
        for child in node.children:
            yield from _walk(child)


def _accumulate(effect_node, counts, totals, errors, category):
    try:
        effect = read_effect(effect_node)
        counts[effect.match_name] += 1
        if effect.parameter_field == "CompressedParameter/BILZ":
            totals["bilz_decoded_bytes"] += effect.decoded_parameter_bytes
        elif effect.parameter_field:
            totals["opaque_parameter_bytes"] += effect.stored_parameter_bytes
    except EffectParameterError as exc:
        body = g(effect_node, "BODY")
        match = g(body, "MatchName") if body is not None else None
        errors.append({"category": category,
                       "effect": match.text() if match is not None else "unknown",
                       "error": str(exc)})


def _sequence_inventory(project: EzpProject, epj_name: str) -> dict:
    roots = parse(project.entries[epj_name])
    root = roots[0]
    sequence_node = g(root, "TimelineSequence")
    if sequence_node is None:
        return {"file": epj_name, "error": "missing TimelineSequence"}
    sequence = read_sequence(project.entries[epj_name])
    settings = g(g(sequence_node, "TimelineSequenceSettings"), "BODY")
    name = g(settings, "Name")

    filters = Counter()
    transitions = Counter()
    keyers = Counter()
    processing_nodes = Counter(n.name for n in _walk(sequence_node)
                               if n.name in PROCESSING_NODE_NAMES)
    totals = Counter()
    parameter_errors = []
    speed_clips = 0
    transition_references = 0
    clip_count = 0
    track_rows = []

    for track in sequence.tracks:
        body = g(track.node, "BODY") if track.node is not None else None
        clip_list = g(body, "ClipList") if body is not None else None
        clips = clip_list.children if clip_list is not None else []
        track_rows.append({
            "kind": TRACK_LABELS.get(track.list_type, f"type-{track.list_type}"),
            "number": track.number,
            "name": track.name,
            "clips": len(clips),
        })
        clip_count += len(clips)
        for clip_node in clips:
            clip_body = g(clip_node, "BODY")
            if clip_body is None:
                continue
            speed_clips += int(g(clip_body, "Speed") is not None)
            transition_references += sum(
                1 for key in ("InTransition", "OutTransition")
                if g(clip_body, key) is not None
            )
            filter_list = g(clip_body, "FilterList")
            if filter_list is not None:
                for effect_node in filter_list.children:
                    if effect_node.name == "Filter":
                        _accumulate(effect_node, filters, totals,
                                    parameter_errors, "filter")

        transition_list = g(body, "ClipTransitionList") if body is not None else None
        if transition_list is not None:
            for transition_node in transition_list.children:
                if transition_node.name == "ClipTransition":
                    _accumulate(transition_node, transitions, totals,
                                parameter_errors, "transition")

        mixer_list = g(body, "VideoMixerList") if body is not None else None
        if mixer_list is not None:
            for keyer_node in _walk(mixer_list):
                if keyer_node.name == "Keyer":
                    _accumulate(keyer_node, keyers, totals,
                                parameter_errors, "keyer")

    video_clips = sum(len(t.clips) for t in sequence.tracks if t.list_type == 0)
    audio_clips = sum(len(t.clips) for t in sequence.tracks if t.list_type == 2)
    return {
        "file": epj_name,
        "name": name.text() if name is not None else "",
        "fps": {"numerator": sequence.fps_num, "denominator": sequence.fps_den},
        "tracks": track_rows,
        "clip_records": clip_count,
        "video_clips": video_clips,
        "audio_clips": audio_clips,
        "other_track_clips": max(0, clip_count - video_clips - audio_clips),
        "filters": dict(sorted(filters.items())),
        "transitions": dict(sorted(transitions.items())),
        "keyers": dict(sorted(keyers.items())),
        "processing_nodes": dict(sorted(processing_nodes.items())),
        "speed_clips": speed_clips,
        "transition_references": transition_references,
        "bilz_decoded_bytes": totals["bilz_decoded_bytes"],
        "opaque_parameter_bytes": totals["opaque_parameter_bytes"],
        "parameter_errors": parameter_errors,
    }


def inspect_project(path: str | Path) -> dict:
    project = EzpProject(Path(path))
    settings = project.project_settings()
    return {
        "project": Path(path).name,
        "settings": ({
            "width": settings.width,
            "height": settings.height,
            "fps": {"numerator": settings.fps_num, "denominator": settings.fps_den},
            "sample_rate": settings.sample_rate,
            "channels": settings.channels,
            "bit_depth": settings.bit_depth,
        } if settings else None),
        "sequences": [_sequence_inventory(project, name)
                      for name in project.sequence_names()],
    }


def print_report(report: dict) -> None:
    settings = report.get("settings") or {}
    fps = settings.get("fps", {})
    print(f"Project: {report['project']}")
    if settings:
        print(f"Format: {settings.get('width')}x{settings.get('height')} "
              f"@ {fps.get('numerator')}/{fps.get('denominator')} fps, "
              f"audio {settings.get('sample_rate')} Hz / {settings.get('channels')} ch / "
              f"{settings.get('bit_depth')} bit")
    for seq in report["sequences"]:
        sfps = seq.get("fps", {})
        print(f"\nSequence: {seq.get('name') or seq.get('file')} "
              f"({sfps.get('numerator')}/{sfps.get('denominator')} fps)")
        print(f"  Clip records: {seq.get('clip_records', 0)} total; "
              f"{seq.get('video_clips', 0)} video, {seq.get('audio_clips', 0)} audio, "
              f"{seq.get('other_track_clips', 0)} title/auxiliary")
        for track in seq.get("tracks", []):
            print(f"  Track {track['kind']} {track['number']}: "
                  f"{track['name']!r}, {track['clips']} clips")
        for label, key in (("Filters", "filters"), ("Transitions", "transitions"),
                           ("Keyers", "keyers")):
            values = seq.get(key, {})
            if values:
                print(f"  {label}:")
                for effect_name, count in values.items():
                    print(f"    {count:>4} × {effect_name}")
        print(f"  Processing nodes: {seq.get('processing_nodes', {})}")
        print(f"  Speed-modified clips: {seq.get('speed_clips', 0)}; "
              f"transition refs: {seq.get('transition_references', 0)}")
        print(f"  Parameters: {seq.get('bilz_decoded_bytes', 0)} B BILZ decoded, "
              f"{seq.get('opaque_parameter_bytes', 0)} B opaque; "
              f"{len(seq.get('parameter_errors', []))} decode errors")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="EDIUS .ezp project")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args(argv)
    try:
        report = inspect_project(args.project)
    except Exception as exc:
        print(f"Could not inspect project: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
