# EDIUS-native project reader and renderer — feasibility notes

## Goal and safety rule

The long-term goal is to open an EDIUS `.ezp`, inspect its sequences and timeline,
preview media, and render an output without silently dropping anything. Until an
effect/transition is implemented and compared with an EDIUS reference, the engine
must label it unsupported and refuse a “complete” render. Keeping an effect's
bytes in the project is not the same as reproducing its pixels.

## What `test.rar` contains

The archive on `main` contains five `.ezp` projects and no source video/audio
media. All five parse with the existing project reader. Across them there are
12 sequences at 25 fps and 60000/1001 fps, multiple video/audio/title tracks,
transition references, speed-modified clips, filters and compositing keyers.

The inventory includes, among others:

- EDIUS Video Layouter, Blend, Rect, RasterScroll, Noise, Strobe, OldMovie,
  LoopSlide and WhiteBalance filters;
- proDAD Vitascene filters and transitions, plus Canopus GPUFx TransformX2 and
  CupToCup transitions;
- speed fields on 131 clips in one 59.94 fps project and 25 in another;
- blend keyers and animated opacity/keyframe records.

The archive is useful for structural analysis, but it cannot validate an image
render: the actual media files are not included.

## Confirmed storage observation

Many `CompressedParameter` fields use an envelope:

```text
"BILZ" + uint32 little-endian decoded size + zlib stream
```

The new `syncforge.formats.edifx.decode_bilz()` reads this envelope with a size
limit. This only exposes the plugin payload bytes. The payload schema and the
rendering behavior remain effect-specific; legacy `Parameter` fields stay opaque.

`tools/ezp_inventory.py` reports sequences, tracks, filters, transitions,
keyers, speed fields, and parameter sizes without printing local media paths.
Run it with:

```bash
python tools/ezp_inventory.py path/to/project.ezp
python tools/ezp_inventory.py path/to/project.ezp --json
```

## Hardware and quality constraints

- The i5-4460 uses Haswell-era Intel HD Graphics 4600. The current Intel oneVPL
  README lists legacy support back to Broadwell; that does not establish QSV
  support for this Haswell machine. The exact Windows driver and legacy runtime
  need a hardware probe on the target PC.
- Intel's Media SDK repository is marked discontinued upstream. Do not bundle an
  obsolete runtime or claim QSV is working just because an FFmpeg build exposes
  a `*_qsv` encoder. Detect the actual device/driver and fall back explicitly.
- QSV H.264/HEVC encoding is lossy. “No quality loss” in the mathematical sense
  requires a lossless codec (for example FFV1) or careful smart-rendering of
  untouched compatible segments; neither guarantees high speed for effects.
  Keep “lossless” and “visually transparent” as separate output choices.
- With 8 GB RAM and an integrated GPU sharing system memory, multi-layer effects
  can be CPU/RAM-bound. A faster renderer cannot be promised before measuring on
  the user's actual PC and media.

Reference GitHub projects consulted: [Intel Media SDK](https://github.com/Intel-Media-SDK/MediaSDK),
[Intel oneVPL](https://github.com/intel/libvpl), and
[FFmpeg](https://github.com/FFmpeg/FFmpeg). A targeted GitHub search did not
surface a public, complete EDIUS `.ezp` rendering SDK; that is not proof that no
private or vendor SDK exists.

## Incremental implementation plan

1. **Project graph (in progress):** parse all sequences, native track types,
   source references, clip positions, speed, filter lists, keyer/opacity data,
   and transitions. Preserve original parameter nodes and IDs.
2. **Media and preview:** resolve/relink source paths, decode a still/short
   preview, and show the timeline. Start with cuts and normal-speed clips; do
   not imply effects are active if they are not.
3. **Renderer core:** implement timeline time mapping, audio/video track
   composition, alpha/opacity, basic speed changes, scale/position and simple
   dissolve. Add formats and effects one at a time.
4. **Effect adapters:** implement specific Canopus effects only after decoding
   their parameter schema and comparing test frames. Third-party proDAD
   transitions/filters require the plugin/runtime or a verified equivalent;
   otherwise mark them unsupported and stop a full render.
5. **QSV probe and encoder:** on the target PC, test hardware init, decode and
   encode separately, then benchmark against a CPU path. Offer a true-lossless
   codec separately from QSV H.264 output.
6. **Acceptance:** for each supported feature, render a short EDIUS reference
   clip with the same media/settings and compare frame timing, color, alpha,
   audio sync and image differences. Expand the supported set only when tests
   pass.

### Needed for visual validation

The next useful sample is a short source-media set plus its `.ezp`, with one
plain cut, one speed-modified clip, one layouter/color effect and one transition.
A short EDIUS reference render of that range is needed to validate pixels. If a
project contains an effect for which no verified adapter exists, the prototype
should report that fact rather than silently omit it.
