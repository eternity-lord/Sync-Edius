"""Strict importer for the tested PluralEyes Final Cut Pro 7 xmeml subset.

Refuses constructs whose semantics or EDIUS representation have not been
validated instead of silently dropping them. Audio is accepted as adjacent,
identical channel 1/2 mono pairs and exported as stereo tracks.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from urllib.parse import urlsplit, unquote
import re
import xml.etree.ElementTree as ET

from syncforge.timeline_model import TimelineDoc, TimelineClip, SourceMedia


class PluralEyesError(ValueError):
    pass


@dataclass
class ImportResult:
    timeline: TimelineDoc
    warnings: list[str]


def _num(node, name):
    value = node.findtext(name)
    try:
        return int(value)
    except (ValueError, TypeError):
        raise PluralEyesError(f"Missing or invalid {name} in {node.findtext('name', node.tag)}") from None


def read_pluraleyes(path: str | Path) -> ImportResult:
    p = Path(path)
    raw = p.read_bytes()
    if len(raw) > 50_000_000:
        raise PluralEyesError('XML exceeds the 50 MB safety limit')
    if re.search(br'<!\s*ENTITY\b|<!DOCTYPE[^>]*\[', raw, re.I):
        raise PluralEyesError('XML entity declarations are not supported')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise PluralEyesError(f'Invalid XML: {exc}') from exc
    if root.tag != 'xmeml':
        raise PluralEyesError('Expected Final Cut Pro 7 xmeml XML from PluralEyes')
    sequences = root.findall('.//sequence')
    if len(sequences) != 1:
        raise PluralEyesError(f'Expected exactly one sequence, found {len(sequences)}')
    seq = sequences[0]
    if seq.findtext('rate/timebase') != '60' or seq.findtext('rate/ntsc', '').upper() != 'TRUE':
        raise PluralEyesError('Only the tested 59.94 fps NTSC sequence is supported')
    width = seq.findtext('./media/video/format/samplecharacteristics/width', '1920')
    height = seq.findtext('./media/video/format/samplecharacteristics/height', '1080')
    if (width, height) != ('1920', '1080'):
        raise PluralEyesError('Only the tested 1920 × 1080 sequence is supported')
    doc = TimelineDoc(name=seq.findtext('name') or 'PluralEyes Sync', fps=Fraction(60000,1001))
    warnings = []
    files = {}
    for f in root.iter('file'):
        if f.get('id') and f.findtext('pathurl'):
            old = files.get(f.get('id'))
            if old is not None and old.findtext('pathurl') != f.findtext('pathurl'):
                raise PluralEyesError('File ID references multiple media paths')
            files[f.get('id')] = f
    media = {}
    mismatch = 0

    def clip_item(c):
        nonlocal mismatch
        if c.find('filter') is not None or c.find('timeRemap') is not None:
            raise PluralEyesError('Effects and speed changes are not supported')
        if c.findtext('enabled', 'TRUE').upper() != 'TRUE':
            raise PluralEyesError('Disabled clips are not supported')
        f = c.find('file')
        if f is None:
            raise PluralEyesError('Clip has no file reference')
        if not f.findtext('pathurl'):
            f = files.get(f.get('id'))
        if f is None or not f.findtext('pathurl'):
            raise PluralEyesError('Could not resolve clip file path')
        if f.findtext('rate/timebase') != '60' or f.findtext('rate/ntsc', '').upper() != 'TRUE':
            raise PluralEyesError('Mixed or unsupported source frame rates')
        sr = f.findtext('media/audio/samplecharacteristics/samplerate', '48000')
        if sr != '48000':
            raise PluralEyesError('Only 48 kHz source audio is supported')
        u = urlsplit(f.findtext('pathurl'))
        if u.scheme.lower() != 'file' or u.netloc.lower() not in ('', 'localhost'):
            raise PluralEyesError('Only local Windows file URLs are supported')
        media_path = unquote(u.path).lstrip('/').replace('/', '\\')
        if not re.match(r'^[A-Za-z]:\\', media_path):
            raise PluralEyesError('Only absolute Windows drive paths are supported')
        start, end, source_in, source_out = (_num(c, k) for k in ('start','end','in','out'))
        duration = end - start
        if start < 0 or source_in < 0 or duration <= 0:
            raise PluralEyesError('Negative clip positions and empty clips are unsupported')
        diff = duration - (source_out - source_in)
        if abs(diff) > 1:
            raise PluralEyesError('Source and timeline lengths differ by more than one frame')
        if diff:
            mismatch += 1
        declared = _num(f, 'duration')
        if declared <= 0:
            raise PluralEyesError('Missing or invalid source duration')
        if media_path not in media:
            media[media_path] = SourceMedia(path=media_path, name=f.findtext('name') or c.findtext('name') or media_path.rsplit('\\', 1)[-1], duration_frames=max(declared, source_in+duration), fps=doc.fps, size=0)
        else:
            media[media_path].duration_frames = max(media[media_path].duration_frames, declared, source_in+duration)
        return TimelineClip(media=media[media_path], start_frame=start, in_frame=source_in, duration=duration)

    vt = seq.findall('./media/video/track')
    at = seq.findall('./media/audio/track')
    if not vt or len(vt) > 3 or len(at) > 8 or len(at) % 2:
        raise PluralEyesError('Requires 1–3 video tracks and up to four stereo pairs')
    def validate_track(t):
        if t.findtext('enabled', 'TRUE').upper() != 'TRUE':
            raise PluralEyesError('Disabled tracks are not supported')
        if t.findall('transitionitem'):
            raise PluralEyesError('Transitions are not supported')
    for i, t in enumerate(vt, 1):
        validate_track(t)
        track = doc.add_track(f'V{i}', 'video')
        track.clips.extend(clip_item(c) for c in t.findall('clipitem'))
        if not track.clips:
            raise PluralEyesError('Empty video tracks are not supported because they could shift track order')
    for i in range(0, len(at), 2):
        a,b = at[i:i+2]
        validate_track(a); validate_track(b)
        aa,bb = a.findall('clipitem'),b.findall('clipitem')
        if not aa or len(aa) != len(bb):
            raise PluralEyesError('Audio channels must be nonempty matching stereo pairs')
        track = doc.add_track(f'A{i//2+1}', 'audio')
        for c,d in zip(aa,bb):
            if any(c.findtext(k) != d.findtext(k) for k in ('start','end','in','out')):
                raise PluralEyesError('Audio channels differ in timing')
            cf,df = c.find('file'),d.find('file')
            if cf is None or df is None or not cf.get('id') or cf.get('id') != df.get('id'):
                raise PluralEyesError('Audio channels must refer to the same file')
            if (c.findtext('sourcetrack/trackindex'),d.findtext('sourcetrack/trackindex')) != ('1','2'):
                raise PluralEyesError('Only channel 1/2 stereo pairs are supported')
            if d.find('filter') is not None or d.findtext('enabled','TRUE').upper() != 'TRUE':
                raise PluralEyesError('Audio effects or disabled clips are unsupported')
            clip=clip_item(c); clip.audio_only=True; track.clips.append(clip)
    if not any(t.clips for t in doc.tracks):
        raise PluralEyesError('Sequence has no clips')
    problems=doc.validate()
    if problems:
        raise PluralEyesError('\n'.join(problems))
    if mismatch:
        warnings.append(f'{mismatch} clips differ by one frame between source and timeline; timeline length was used.')
    warnings.append('Audio channels were combined into stereo tracks; clip links are not preserved.')
    warnings.append('Media paths are preserved; files may require relinking. Template metadata may remain.')
    return ImportResult(doc,warnings)
