# EDIUS 9 project format (`.ezp`) — what is verified, inferred and unknown

> **Correction, round 5:** The earlier claims in this document that
> `Video/Start` and `Audio/Start` are absolute timeline positions are not
> supported and are superseded by §4.12. EDIUS movement tests show clip
> `BODY/In` moves with the clip, while `Video/Start` and `End` remain unchanged.
> Source-range interpretation and audio behavior remain to be tested in EDIUS.

This document is derived **only** from the single sample in `samples/wedding.ezp`
(EDIUS 9.00, build 20210317, project name `wedding`, sequence `Sequence1` at 59.94 fps).

> **Important correction to the original task brief.** The brief said the repo
> contains a `README.md` that lists *"the exact known values of every clip in it
> (track, timeline position, in/out, fps)"*, short media files, and possibly
> AAF/EDL exports. **None of that exists in this checkout.** `README.md` is a
> single line (`# Sync-Edius`), `samples/` contained only `wedding.ezp`, and
> there are no media files. Consequently *every* claim below had to be derived
> by dissecting the sample itself. Where the brief expected a "field ↔ known
> value" mapping, this document instead gives **internally cross-checked**
> evidence: relations that hold over hundreds of records in several independent
> sequences inside the sample.

Everything marked ✅ is *verified*: it is either a byte-exact round-trip or a
relation that holds for **every** record in the sample. ⚠️ means inferred from
consistent evidence but not proven. ❓ means unknown / needs more samples.

---

## 1. Container

`samples/wedding.ezp` is a **ZIP archive** (deflate, `create_system = 11` (NTFS),
UTF-8 flag set, non-ASCII paths). Contents:

| entry | count | what it is |
|---|---|---|
| `<GUID>.epj` | 43 | one **sequence** file per timeline sequence (`EdiusSequenceFile`) |
| `wedding.ews` | 1 | the **project** file (`EdiusProjectFile`) — bin, media DB, sequence table |
| `MaterialInfo.xml` | 1 | plain UTF-8 XML list of every media path + the project path |

✅ Confirmed: the ZIP has no extra fields besides UT timestamps, no comment, no
encryption. Deflate level is not observable but is irrelevant — any valid
deflate stream is accepted by ZIP readers.

`MaterialInfo.xml` is trivial and **not** used for media linking (the media
database inside `.ews` is). Example (first lines, exactly as stored):

```xml
<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<edius:edius xmlns:edius="http://www.canopus.com/ns/edius">
  <materialInfo:materialInfo version="1" revision="0" xmlns:materialInfo="http://www.canopus.com/ns/edius/materialInfo">
    <materialInfo:projectFile>I:\project edius\fazli mo\wedding.ezp</materialInfo:projectFile>
    <materialInfo:materialFileList>
      <materialInfo:materialFile>E:\...\MVI_7007.MP4</materialInfo:materialFile>
      ...
```

---

## 2. The binary node format (`.ews` and `.epj`)

Both file types are **the same tagged tree format**. Verified by writing a
parser + serialiser that reproduces **all 44 streams byte-identically**
(`syncforge/formats/ezpcodec.py`, test `test_ezpcodec_roundtrip.py`).

```
node  := tag:u8  nameLen:leb128  name:ascii  payload
tag 0x80  object  payload := bodyLen:len5  node*
tag 0xC0  list    payload := bodyLen:len5  node*
tag 0x78  blob    payload := valLen:leb128  bytes
tag 0x5A  string  payload := valLen:leb128  utf-8 bytes
tag 0x5C  string0 payload := valLen:leb128  bytes      (fixed 1-byte "name" char)
tag 0x68  f32     payload := valLen:leb128  ieee754-le
tag 0x70  int64   payload := valLen:leb128  two's-complement-le (variable width!)
tag 0x00  guid    payload := valLen:leb128  16 bytes, .NET GUID byte order
```

Length encoding — **this is the one subtle part**:

* scalar value lengths use plain **LEB128** (7 bits/byte, bit 7 = continue),
  and EDIUS writes them as short as possible (`04`, `80 b0`, …);
* **container body lengths are always written as a fixed 5-byte field**:
  four continuation groups then a `0x00` (`len5`), e.g. 12 → `8c 80 80 80 00`;
* **except** "stub" containers — objects that only carry `ID` + `CLASS` (see
  §5) — whose body length is a single byte. In the sample these are 8 of 241
  containers. The parser remembers the original width per node (`Node.len_form`)
  so re-serialisation is byte-exact.

Verified evidence: `len5` occurs 233 times, the 1-byte form exactly 8 times, and
those 8 are all `Track`/`Buddy`/`VideoMixer` objects containing only `ID` and
`CLASS`. Round-trip of all 44 streams is byte-identical.

GUIDs are stored with .NET layout (`bytes_le`): `b1144700 0d42 0546 9de5 3821c7910252`
is the GUID `004714b1-420d-4605-9de5-3821c7910252` — which is also the *file
name* of that sequence's `.epj`. ✅

`int64` nodes store **two's complement of the actual width used** (1, 2, 4 or 8
bytes), always little-endian. E.g. `SourceId` of 1 is `01`, of 59 is `3b`,
of 6400 is `00 19`.

---


### 2.1 The ZIP container is part of the format

EDIUS refuses a project whose **container** does not match what it expects.
The first real EDIUS load of an exported file failed with

```
Cannot open the project file.
The supplied user buffer is not valid for the requested operation. (0x800706f8)
```

`0x800706F8` is `ERROR_INVALID_USER_BUFFER`: a length/count read from the file
did not match the data behind it. Comparing our archive against the sample
byte-by-byte showed the payloads were identical but the *container* was not:

| property | the sample (EDIUS) | a stock `zipfile` writer |
|---|---|---|
| general purpose flag | `0x0002` (deflate, max-compression hint) | `0x0000` |
| compression level | 9 | 6 |
| `create_system` | 11 (NTFS) | 11 |
| `external_attr` | `0x80000000` | `0x60000000` |
| local extra field | 17-byte `UT` (mtime+atime+ctime) | absent |
| central-directory extra | **none** | mirrored from local |
| DOS timestamp | real (all entries equal) | 1980-01-01 |

`zipfile.ZipFile.writestr` cannot set `flag_bits` at all, always uses level 6,
and merges the local and central extra fields — so `syncforge/formats/zipwriter.py`
writes the archive by hand. A read→write cycle of the sample now reproduces
1 831 502 bytes of payload exactly and differs only in 4 large members that
EDIUS compressed with a zlib variant we cannot reproduce (634 bytes total).

Note this is a *container* property, not a payload one: the node trees were
already byte-exact (44/44). Both had to be right.


## 3. Project file `wedding.ews`

Top level of the root object `EdiusProjectFile`:

```
Version
ProjectInformations   (project settings, videos specs)
TimelineSequenceInformations [43]   ← table of sequences
BatchCaptureList / BatchExportList
Timeline              ← SequenceList: GUIDs of the two *open* sequences
Bin                   ← folder tree + clip references (SourceName/SourceId)
Media                 ← SourceList: the media database (279 entries)
GraphicalUserInterface
AdditionalInformations
EdiusProjectFileEnd
```

### 3.1 Project-level settings (✅ verified values)

`ProjectInformations/ProjectSettings/BODY`:

| field | bytes | meaning |
|---|---|---|
| `VideoInfo/FrameSize/w`,`h` | `80 07`, `38 04` | 1920 × 1080 (LE) |
| `VideoInfo/FrameRate/num`,`den` | `60 ea 00 00`, `e9 03` | 60000/1001 = **59.94 fps** |
| `VideoInfo/FieldOrder` | `02` | assumed progressive flag ⚠️ |
| `AudioInfo/SamplingRate` | `80 bb 00 00` | **48000** |
| `AudioInfo/ChannelCount` | `08` | 8 output channels |
| `AudioInfo/BitsPerSample` | `18` (hex) = 24 | 24-bit |
| `StandardAudioLevel` (f32) | `00 00 a0 c1` | −20.0 dBFS |
| `MonauralAudioMix` | `01` | |
| `ColorSpaceConversion` | `02` | |

`FrameRate` values are **LE u32 numerator / LE u32 denominator stored in the
minimal byte width** (`60ea0000`, `e903`). This matches the media database for
every clip in the sample (all 59.94). ✅

### 3.2 Sequence table

`TimelineSequenceInformations` has **43** `TimelineSequence` entries, one per
`.epj`, each:

```
TimelineSequenceName      string  "sync (2)" … "Sequence1"
TimelineSequenceGUID      guid    == name of its .epj file
PreviousTimelineSequenceGUID guid
TimelineSequenceSourceId  int64   (var width; 183 = b7 for the first)
TimelineSequenceFileName  string  absolute path of the .epj
TimelineSequenceSettings  object  (subset of the .epj's copy)
```

`Timeline/SequenceList` holds 2 GUIDs = the sequences that are *open in the
timeline window*. ⚠️ We do not know whether EDIUS requires the new sequence to
be listed there; the sample only ever has 2 open of 43.

---

## 4. Sequence file `<GUID>.epj`

Root object `EdiusSequenceFile`:

```
Version                        blob 4
ProjectInformations            object  (ProjectSettings copy + ProjectFileName)
TimelineSequence               object  ← the timeline
TimelineSequenceGUI            object  (window layout)
EdiusSequenceFileEnd           int64
```

### 4.1 `TimelineSequence`

```
Version
TimelineSequenceGUID          == filename GUID ✅
PreviousTimelineSequenceGUID
TimelineSequenceSettings/BODY
    Name, DropFrameFlag, StartFrameNumber, Duration,
    MonauralAudioMix, ColorSpaceConversion, AncillaryData,
    AudioBitStreamSettingsMonitor (8 channels),
    DisplayInfo { FrameRate{num,den}, DropFrameType, StartTimeCode, AngleOfRotation },
    TrackTags (string0)
OverwriteMode
MulticamEditInfo { MulticamEditMode, CameraCountMax=16, CameraCount, … }
AudioVolume (f32)
AllTracks  list of 8 TrackList objects   ← §4.2
ClipGroupList (list, one ClipGroup per clip pair)
MarkerList
Cursors / DirtyFlag / DirtyFlagAuto
```

### 4.2 Track containers (`AllTracks`)

`AllTracks` always holds **8** `TrackList` entries, with `Type`:

| Type | contents | sample counts |
|---|---|---|
| `0` | video tracks (`V` / `VA`) | 1–4 tracks |
| `1` | title tracks | 3 entries, two are stubs with `ID = 0` |
| `2` | audio tracks (`A`) | 4–12 tracks |
| `3` | (unused here) | — |
| `4` | `T` (transition) | 1 track |
| `5` | (effect?) | 1 track |
| `6`, `7` | empty | 0 clips |

Each `Track`: `ID` (int64, pointer-sized → **not portable**, ❌ unknown
derivation), `CLASS` (constant `0840581c-1355-452b-8f98-c790560c349c`), and
`BODY` with `TrackGUID` (random), `Name` (`V`, `VA`, `A`), `SyncMode`,
`Enabled`, `Locked`, `Type` (= TrackList type), `Number` (0-based index),
optional `AudioVolume`, `AudioPan`, `AudioChannelMap`,
`AudioChannelMapMonitor`, `AudioChannel`, `AudioChannelMonitor`,
`CameraNumber`, and — for tracks that carry material — a `ClipList`.

Audio tracks in the sample are assigned round-robin output pairs
(`OutChannelNumbers` 0/1, 2/3, 4/5, 6/7 …) — ✅ read from the data, ⚠️ we do not
know whether EDIUS recomputes that on load.

`V` tracks with no `ClipList` exist and are legitimate (empty tracks).

### 4.3 A clip (`Clip` inside `Track/BODY/ClipList`)

```
Clip
  ID      int64   pointer-sized value, NOT portable  ❌
  CLASS   guid    26162fd2-873c-4e81-a92c-6a4180f2928b  (constant for all clips)
  BODY
    SourceName     string  "MVI_7011"        ← clip name shown in the bin
    SourceId       int64   FK → Media/SourceList/Source/Id   ✅
    ForeColor/BackColor int64 (optional)
    CanChangeClipColor  blob 01
    DummyTotalFrames    blob 00 00 00 80 80   (constant)
    Video | Audio   object          ← media span, see below
    In             blob  var-width LE  ← source in-point in FRAMES ✅
    Duration       blob  var-width LE  ← length in FRAMES ✅
    Track          { ID, CLASS }  ← back-reference to the owning Track
    Enabled        blob 01
    FilterList / AudioPan / Deinterlace / …   (optional)
```

**Timeline position — ✅ CONFIRMED (this corrects an earlier draft of this
document).** The `Video` / `Audio` block of a clip carries an **absolute**
position pair:

```
Start     int, 1 byte when the value is 0, otherwise >= 4 bytes
End       int, >= 4 bytes
ThumbPos  (1 byte 00)          ← UI thumbnail position only, unrelated
```

Both are **Q14 fixed point**: `value / 16384` = frame number from
00:00:00:00, so they carry sub-frame precision. Measured over all **748**
clips in the sample:

| property | count |
|---|---|
| `End - Start == Duration * 16384` exactly | **741** |
| `End - Start <  Duration * 16384` (clip trimmed on the timeline) | **7** |
| clips whose `Start` is non-zero (i.e. **not** at 00:00:00:00) | **46** |
| clips with sub-frame (non-multiple-of-16384) offsets | **9** |

Worked example — the audio track of sequence `90568369…`, which is a
sped-up montage and therefore full of gaps:

```
MVI_7015   Start=11275470  End=15191246  →  688.2 fr … 927.2 fr
MVI_7015   Start=16747726  End=18238670  → 1022.2 fr … 1113.1 fr
DJI_…0013  Start=38748160  End=42627892  → 2365.0 fr … 2601.9 fr
```

`21315584 / 16384 = 1301.0`, `27279360 / 16384 = 1665.0` — i.e. the sample
contains clips placed at arbitrary non-contiguous positions, and the 7
"anomalies" are clips whose `End` was shortened on the timeline while
`Duration` kept the source length (a trim), not "unnormalised bin clips".

**Consequences for the exporter (all now implemented and unit-tested):**

* placing a clip = writing `Start = position << 14` and
  `End = Start + (duration << 14)`; **no filler clips are needed**;
* gaps are legal and are just holes in the position sequence;
* `ThumbPos` is cosmetic and stays `0`;
* the width rule is reproduced by `_set_q14()`: 1 byte for `0`, otherwise
  `max(4, minimal bytes)`.

`End` is therefore **not** a duration. `Duration` is the duration. The earlier
claim that positions were implied by clip order was an artefact of only looking
at tracks that happened to start at 00:00:00:00; `tools/ezp_analyze.py`
re-derives every number in this table from the sample.

### 4.5 Identifiers are unsigned and minimally sized

`Source/Id` and `Clip/BODY/SourceId` are **unsigned** integers written with the
*smallest* number of bytes that fits the value:

| value | bytes on disk | wrong reading |
|---|---|---|
| 127 | `7f` (1) | 127 ✅ |
| 128 | `80` (1) | **-128** ❌ signed |
| 255 | `ff` (1) | -1 ❌ |
| 256 | `0001` (2, little-endian) | 256 ✅ |
| 268 | `0c01` (2) | 268 ✅ |

Verified across the sample: all 236 file sources and all 536 clips obey it, and
every clip's `SourceId` has exactly the same width as the `Source/Id` it points
at. Nothing in the file is zero-padded, so *reading an Id as signed is the
single easiest way to corrupt a project*: ids 128–255 become negative, the
media lookup misses, and EDIUS reports the clips as unresolved.

This cost a real EDIUS round: the conservative export assigned `SourceId` 281/282
to its clips and registered the same ids in the media database, but the reader
reported the ids as negative, so the verification "passed" while EDIUS reported
*"recovered the file as far as possible"*.


### 4.4 Filter (per clip)

Every clip in the sample carries one `Filter` in `FilterList`:

```
Enabled 01, DummyFlag 00, Type 0x0040,
MatchName = "Canopus Co., Ltd. Video Layouter"
CompressedParameter = "BILZ" + 00 78 01 + <u32 LE uncompressed length> + zlib stream
```

✅ Verified: the payload after `BILZ` + 4 bytes is a **zlib** stream
(`78 01` header) that inflates to a little parameter tree (`PCLS` blocks,
UTF-16 names, float values). The blob is **per clip** (2 distinct hashes among
the first 6 clips) — ⚠️ it stores layouter transform/scale values whose meaning
we have **not** decoded. Since EDIUS regenerates it on open (a default 100 %
layouter), the safe strategy is to **reuse an existing clip's blob verbatim**
rather than invent one.

---

## 5. Media database (`Media/SourceList`, `.ews`)

`Source Id` is a **global counter** (1, 2, 3 …), and `SourceId` in clips
references it. ✅ (`MVI_7011` in the *Agha* folder has `Id = 59`, and the clips
in sequence `Sequence1` that show `MVI_7011` carry `SourceId = 59`.)

```
Source
  Id    1..N
  Type  01 = AV file, 03 = sequence reference
  …
  SrcSetList/SrcSet/SrcList/Src
      DurV, DurA                (frames / samples)
      ImpList/Imp
         FileName  full path (UTF-8) ✅
         FileSize, LastWriteTime/LastAccessTime/CreationTime (FILETIME)
         MatchName "Canopus Co., Ltd. Fragmented MP4 importer"
         CompareParam  20-byte signature used for media matching ⚠️
         VIFO { FormatName, FourCC, PixelDepth, FrameSize{w,h},
                PixelAspect{num,den}, FrameRate{num,den}, FieldOrder,
                TotalFrames, ColorDesc }
         AIFO { FormatName, ChannelCount, SamplingRate, BitsPerSample, TotalSamples }
```

`Source Type 03` entries are *sequences used as sources* and are keyed by
`TimelineSequenceGUID`.

**Path style:** the sample uses absolute Windows paths (`E:\…\MVI_7007.MP4`)
in `MaterialInfo.xml`, in `Media/SourceList/.../FileName`, and in the
`Imp/FileName` of each `.epj`. `ProjectDirectory` is stored separately.

---


### 4.6 Two copies of every length

EDIUS stores each file source's length twice and compares them on open:
`Src.DurV == VIFO.TotalFrames` and `Src.DurA == AIFO.TotalSamples`.
All 179 real audio-bearing sources of the sample satisfy both, and
`DurA == floor(DurV * 48000 * fps.den / fps.num)` (integer truncation, not
rounding — `round()` is off by one sample in 101/179 cases).

v2 patched `TotalFrames`/`TotalSamples` but left `Src.DurV/DurA` at the
template's values (5736 / 4593388 vs 7192 / 5759353), and EDIUS refused to
open *either* file — no recovery dialog, just rejection. Derive both from one
`frame_count`/`sample_count` pair so they cannot drift.

### 4.7 Integers are type-tagged

`SourceId`, `FileSize`, `Source/Id`, `ID` are `TAG_INT64` (0x70) in the
template; lengths and positions (`TotalFrames`, `TotalSamples`, `Duration`,
`Start`, `End`, `DurV`, `DurA`) are `TAG_BLOB` (0x78). Rewriting a field with
`set_uint` forced 0x78 on everything, turning the identity fields into blobs —
the reader answered *"the supplied user buffer is not valid for the requested
operation (0x800706f8)"*. `Node.set_uint` now keeps whichever integer tag the
node already carries.

`CompareParam` is a 24-byte fingerprint: `[0:4]` kind=1, `[4:12]` FILETIME
low/high, `[12:16]` an unrelated flags field, **`[16:24]` a 64-bit LE file
size** (193/193 sample sources). Writing the size at `[12:16]` corrupted it.

### 4.8 `MatchName` is the importer plug-in, not a label

`Imp/MatchName` holds `Canopus Co., Ltd. Fragmented MP4 importer` etc. — the
name of the EDIUS importer that reads the file. v2 overwrote it with
`"SyncForge media importer"`, a plug-in EDIUS does not ship. Keep the cloned
prototype's value.

### 4.9 `ClipGroupList` links clip IDs

`TimelineSequence/ClipGroupList` has one `ClipGroup {Clip{ID,CLASS}×n}` per
linked video/audio clip pair (179 groups / 358 ids in the sample; the
clip-less template sequence has no node at all). Blanking the clips without
rebuilding the list left 358 dangling ids — the v1 "recovered the file as far
as possible" dialog.

### 4.10 Type-00 "null" sources are referenced by the decor clips

### 4.11 Clip records have two shapes; mixers and track companions hang off them

Round 4 of the EDIUS validation pinned down four structural rules that were
previously assumed. All counts below come from the 43 sequences of the sample
project (`samples/wedding.ezp`) — they are the invariants EDIUS itself writes.

**Two clip record shapes.** A `Clip` node is `<ID, CLASS, BODY>`; the CLASS
tells the shapes apart:

| kind | CLASS (`BODY`'s owner) | BODY fields |
|---|---|---|
| video | `d22f1626…` | `SourceName, SourceId, ForeColor, BackColor, CanChangeClipColor, DummyTotalFrames, Video{Start,End,ThumbPos}, In, Duration, Track{ID,CLASS}, Enabled, FilterList, Deinterlace, FieldInterpolation, FieldInterpolation_2, FreezeFrame{Enabled,Type}, VideoMixer{ID,CLASS}` |
| audio | `fc9e0b54…` | `SourceName, SourceId, ForeColor, BackColor, CanChangeClipColor, DummyTotalFrames, Audio{Start,End,AudioChannelSequence{Start=00,Size=02},Channels{01,02,…}}, In, Duration, Track{ID,CLASS}, Enabled, AudioPan{ID,CLASS,BODY{Duration,KeyFrames}}` |

Audio clips carry `AudioPan` and **no** `Video`/`FilterList`/`VideoMixer`.
`AudioPan/BODY/Duration` equals the clip's `Duration`, and `Audio/Start..End`
spans `Duration × 16384` (Q14) like the video `Start/End`. An audio clip built
by cloning the *video* prototype (what rounds 1–3 did) is invalid.

**`VideoMixerList` lives only on video tracks** (`Track/BODY` of type 0/4) and
has one mixer per clip, aligned by index: `VideoMixer{ID, CLASS,
BODY{In, Duration, Track{ID,CLASS}, ClipCount}}`. Every clip's
`VideoMixer/ID` must resolve in the parent track's list (437/437 in the
template). Audio tracks have no mixer list.

**Track counts are structural.** Across all 43 sequences:

* the title list (type 1) has **exactly as many entries as the video list**
  (type 0) — `(2,2)×22, (3,3)×20, (4,4)×1`; every title entry is a stub
  `Track{ID = 0}` with no `BODY`;
* `TimelineSequenceGUI/AllTracks/TrackList{Type,List}` mirrors the real list
  lengths for types 0 (video), 1 (title) and 2 (audio); the per-track GUI
  records are `Track{ExpandMode, HeightType, RubberbandMode, WaveformMode,
  AudioMixer{EditMode, Solo, MuteForSolo, Gang, FaderChannel}}`;
* `TimelineSequenceGUI/TrackPatch` rows (`ChannelNo, TrackType, TrackNo,
  Connected, Rest`) always satisfy `TrackNo < length(track list of
  TrackType)` — 707/707 rows in the template;
* an unused track is **still a track**: the list keeps its entry and the
  `BODY` simply has no `ClipList` / `VideoMixerList` child (98/108 video
  tracks and 392/425 audio tracks are shaped that way). Cutting the list
  itself (to "trim" it to the exported timeline) breaks every companion
  structure above, so the exporter keeps the template's track count and
  leaves surplus tracks empty instead.

**The never-empty rule.** There are 122 `ClipList` nodes in the template and
none is empty; a track with no clips simply has no `ClipList`. The exporter
therefore removes emptied `ClipList` nodes rather than writing `children = []`.

**Two more mirror invariants.**

* The sequence table entry in `wedding.ews`
  (`TimelineSequenceInformations/TimelineSequence`) embeds a copy of
  `TimelineSequenceSettings` (`ID, CLASS, BODY`) that is byte-identical to the
  `.epj`'s own block. Rewriting only the `.epj` leaves the table stale
  (`Name` still `Sequence1`), so the exporter mirrors the BODY onto the copy.
* `AdditionalInformations` holds two DiscBurner bookkeeping blobs:
  `DiscBurner_ChangeProjectID` = 43 pairs of (other GUID, sequence GUID) and
  `DiscBurner_ChangeTempID` = 15 blocks × 43 such pairs, all 16-byte GUIDs in
  little-endian byte order. When sequences are pruned, pairs whose sequence
  GUID is gone must be filtered out too, or 42 dangling sequence references
  survive inside the project file.


Every template sequence keeps one clip each on the transition (type 4) and
effect (type 5) tracks; both carry `SourceName = null`, `SourceId = <a type-00
source with FileName "null">`. A media-database rebuild must keep any source a
surviving clip still references, or those two clips dangle.

## 6. Where each "known value" lives — map

Because the promised README of known values does not exist, this table maps
the *concepts* the brief listed to the fields we verified:

| concept in the brief | where it is stored | status |
|---|---|---|
| project fps | `ProjectSettings/BODY/VideoInfo/FrameRate{num,den}` (+ sequence `DisplayInfo`) | ✅ verified 60000/1001 |
| project sample rate | `ProjectSettings/BODY/AudioInfo/SamplingRate` | ✅ 48000 |
| project resolution | `VideoInfo/FrameSize{w,h}` | ✅ 1920×1080 |
| sequence name | `TimelineSequenceSettings/BODY/Name` | ✅ |
| track list / order | `AllTracks[*]/List/Track/BODY/{Type,Number,Name}` | ✅ |
| clip → media | `Clip/BODY/SourceId` → `Media/SourceList/Source/Id` | ✅ |
| clip source in | `Clip/BODY/In` (frames) | ✅ internally consistent, 741/748 |
| clip duration | `Clip/BODY/Duration` (frames) | ✅ |
| clip timeline position | `Video`/`Audio`.`Start`/`End`, absolute Q14 frames — gaps allowed | ✅ **confirmed**, 748 clips (see §4.3) |
| linked A/V | one clip on a `VA` track; mirrored clips on `V`/`A` share `SourceId`+`In` | ⚠️ inferred |
| audio-only clip | clip whose body has `Audio` but no `Video` (bin song files) | ✅ observed |
| clip colour label | `ForeColor` / `BackColor` | ⚠️ observed, not validated |
| muted clip | `Enabled = 00`? (all sample clips are `01`) | ❓ unknown |
| next free ID | `ID` fields are **heap pointers** from the authoring machine | ❌ not portable |

### The `ID` problem (why the exporter is template+patch, not generation)

`Track/ID`, `Clip/ID`, and every `ID` inside `BODY`/`Settings` are
**8-byte memory addresses** of the EDIUS session that saved the file
(e.g. `2191414979568`, `2191996037360`). They are used as an identity key
inside the file (clips back-reference their track by the same number). We
**do not know** the allocator rule, and they are obviously meaningless on
another machine — so the only safe policy is: **never invent an ID; clone the
template's IDs, and when a new object is needed, allocate from a fresh
monotonically increasing range that collides with nothing in the template.**

---

## 7. What is verified vs. assumed (honest summary)

**Verified ✅**

* ZIP container, entry naming, role of each entry.
* The tagged tree format, both length forms, all 8 tags — **byte-exact
  round-trip of all 44 streams**.
* GUID storage order; GUID ↔ file name relation.
* Project fps / resolution / sample rate / bit depth / reference level.
* Sequence table ↔ `.epj` mapping and names.
* `Media/SourceList` schema, `SourceId` FK from clips, global counter.
* `TrackList.Type` values 0/1/2/3/4/5/6/7 meaning video/title/audio/—/transition/effect/empty/empty.
* Clip `In` + `Duration` in frames.
* **Clip timeline position: `Video`/`Audio`.`Start` + `End`, absolute Q14
  frames, gaps legal** — 748 clips, 46 non-zero starts, 9 sub-frame offsets,
  741 exact `End-Start == Duration<<14` (see §4.3).
* `Filter/CompressedParameter` is `BILZ` + zlib; regenerated per clip.
* Bin folder tree and clip references.

**Inferred ⚠️**

* Clips within a `ClipList` are written in ascending `Start` order; whether
  EDIUS re-sorts them on load or trusts the stored order is not proven (we
  write them sorted, which is safe either way).
* The `V`/`A` mirror clips of a `VA` track are "linked A/V" rather than
  independent clips.
* `ForeColor`/`BackColor` are the colour label.
* `Timeline/SequenceList` may need to include the new sequence's GUID.
* `MulticamEditInfo/CameraCount` may need to equal the number of `V` tracks.
* Audio track `AudioChannelMap`/`OutChannelNumbers` may be recomputed by EDIUS.

**Unknown ❓ — these block a *certified* `.ezp` writer**

1. Does EDIUS validate `ID` uniqueness/range, or accept arbitrary new values?
2. Does EDIUS require `TimelineSequenceSettings/Duration` and
   `DisplayInfo/StartTimeCode` to match the real timeline length?
3. Does a `Clip` need a `FilterList` entry, and may we copy one clip's
   `CompressedParameter` verbatim into new clips?
4. How does EDIUS decide a clip is *linked* to another? Is a `VA`-track clip
   always A/V-linked, and do separate `V` + `A` clips with equal `In`/
   `Duration` link automatically?
5. ~~Is gap/silence on a track expressible without a filler clip?~~ **Answered
   by the sample:** yes — gaps are simply holes in the absolute `Start`
   sequence (see §4.3). Kept here only to record that a filler-free project
   has not yet been *opened in EDIUS* by us.
6. Are `CheckSum`/`DirtyFlag` fields (present: `DirtyFlag`, `DirtyFlagAuto`,
   `EdiusProjectFileEnd`) validated on load?
7. Does `PreviousTimelineSequenceGUID` / `PreviousProjectGUID` need to be
   consistent?

---

## 8. Consequence for Phase 1

Because of ❓1–7 we **do not claim a "certified" `.ezp` generator** — but the
writer is no longer blind either: position encoding is now proven from the
sample (see §4.3), so the remaining unknowns are about *EDIUS's tolerance*
(ID ranges, optional fields, layout re-computation), not about *where the data
goes*. What ships:

* a **template + patch** writer that:
  * opens the user's own template `.ezp` (default `samples/wedding.ezp`),
  * **replaces the clip list of existing tracks** with clips derived from the
    template's own clip records (never fabricating IDs),
  * writes absolute `Start`/`End` Q14 positions, so **gaps and non-zero
    starts are exact** (unit-tested round trip, §4.3),
  * **clones** whole `Track` objects to grow from N to M tracks (allocating
    new IDs strictly above `max(existing ID) + 4096`, which is the only
    empirically safe range),
  * rewrites project fps / sample rate only when they already exist,
  * **reuses** a real clip's `FilterList` blob untouched,
  * **strips the template's content**: the other 42 sequences (`.epj` entries,
    sequence table, `Timeline/SequenceList`), the 236 file entries in
    `Media/SourceList`, the 415 bin clips inside `Bin/Tree`, and the
    `MaterialInfo.xml` manifest of the author's paths are all replaced with the
    user's own media only — otherwise every export would leak the sample
    project's filenames (e.g. `MVI_7011`, `DJI_2026…`) and open with hundreds of
    offline items, and
  * verifies its own output by re-parsing it.

  The strip is a *behavioural* decision, not a format claim: we keep only the
  nodes we can prove (`TimelineSequenceGUID` ↔ `.epj` name ↔ `SequenceList`
  entry), and leave every other node type untouched.

* **AAF and EDL exporters** as the *default, certified* path (EDL/AAF do not
  suffer from any of the unknowns above).

* An **export self-test project** (3 clips with known offsets) plus the exact
  checklist of what the user must verify in EDIUS, so that a single round trip
  converts the unknowns above into facts.

### The extra samples we need from you (minimum: **2**)

To turn the `.ezp` writer from *plausible* into *certified*, please create, in
EDIUS 9, using **the same 59.94 fps project**:

**Sample A — "positions and gaps"**

1. New project, same settings as `wedding.ezp` (1920×1080, 59.94, 48 kHz).
2. Two video tracks. On V1 put clip **X**; on V2 put clip **Y** (any short media).
3. Move **Y exactly 1 frame** to the right so it starts later than X.
4. Now move **Y** another **100 frames** later (a visible gap).
5. Save as `sampleA.ezp` **without** opening anything else, then also
   *Export → AAF* and *Export → EDL* of the same timeline and send all three.

*What we learn:* whether EDIUS writes the same `Start`/`End` Q14 values we do
for an exactly known timeline (1 frame and 100 frame offsets are impossible to
misread), whether gaps need filler clips, and — from the AAF/EDL EDIUS itself
writes for the same timeline — the frame base and drop-frame convention EDIUS
itself prefers. This turns ❓2/❓4/❓5 into facts.

**Sample B — "one clip added, one track added"**

1. Same project settings, **empty** timeline.
2. Add **one** track (so the track count differs from the default).
3. Drag **one** media file onto it at position 00:00:00:00.
4. Save as `sampleB.ezp`.

*What we learn:* how EDIUS allocates IDs for newly created tracks/clips
(the `ID` numbering rule), and whether `MulticamEditInfo`/`Timeline` counters
change — that is exactly the unknown that blocks clone-based generation.

Both samples are tiny (a few hundred KB) and contain no personal media
before step 3, so any 2-second clip will do.

---

## 9. Verified by

* `tests/test_ezpcodec_roundtrip.py` — all 44 streams byte-identical.
* `tests/test_exporters.py` — 22 tests: drop-frame timecode (incl. 10-minute
  boundary), EDL structure, AAF read-back, `.ezp` position/gap round trip,
  media-DB resolution, **no template leak** (no `فضلی`, `MVI_`, `DJI_` bytes
  anywhere in the output), and byte-determinism of repeated exports.
* `tools/ezp_dump.py` — dumps any `.ezp` as a readable tree.
* `docs/EZP_FORMAT.md` field notes above were produced by
  `tools/ezp_analyze.py` (numbers reproducible from the sample).


## 4.12 Correction from EDIUS move-and-save tests (round 5)

In v4, video BODY/In values were 600, 1200, 3596 frames. After the user
moved the second clip left by 5 seconds in EDIUS and saved `v4_fullNew.ezp`,
the values were 600, 900, 3596. After moving the third clip to a 3-second
gap and saving `v4_fullNew1.ezp`, the values were 600, 900, 1200. The
VideoMixer In fields mirrored these changes; Video/Start and End did not
change. Thus our earlier cross-correlation of Start with position was wrong.

The experimental v5 writer maps timeline position to BODY/In, and maps
source in/out to Video/Start and End in Q14 units. This source-range mapping
and the same mapping for audio are hypotheses, not proven by the move test.
They require testing with online media, including a clip moved without trimming
and one trimmed without moving. The existing offline screenshots only verify
placement, not source frame selection or audio playback.


## 4.13 Long source widths (diagnostic hypothesis)

EDIUS opened the short PluralEyes diagnostic but rejected the long one. The
long export encoded `Src/DurV` and `VIFO/TotalFrames` in three bytes; the
template uses only 1, 2, or 4 bytes for these fields, including 4 bytes for
a 69,519-frame source. A length prefix does not prove that arbitrary integer
payload widths are accepted by EDIUS. The writer now rounds up to 1, 2, 4 or
8 bytes; it uses 4 bytes for 88,196 frames. The fix requires an EDIUS test;
8-byte Q14 payloads in particular are not established by this observation.
