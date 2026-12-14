SyncForge v3 — everything you reported, fixed at the root
=======================================================

What your tests told me (thank you — this is exactly the feedback I needed):

  repack_only.ezp   (v1)  opened                    -> ZIP container is correct
  selftest_cons     (v1)  "recovered the file"      -> two bugs
  selftest_full     (v1)  0x800706f8                -> three bugs
  v2 conservative   (v2)  does not open at all      -> one bug (unified below)
  v2 full           (v2)  does not open at all      -> same bug

v2 made things WORSE for a single reason: the clip length is stored TWICE and
I only updated one of the copies.  That is why neither file opened at all
instead of opening with a warning.

THE BIG ONE (why v2 opened nothing)
-----------------------------------
Every media source stores its length in two places:
    Src.DurV  ("video duration")   and  VIFO.TotalFrames
    Src.DurA  ("audio duration")   and  AIFO.TotalSamples
On all 236 sources of your sample project those two pairs are EQUAL
(DurV == TotalFrames, DurA == TotalSamples; 0 mismatches).
Also DurA = floor(DurV * 48000 * fps.den / fps.num) exactly (179 of 179 real
sources truncate, they do not round).

v2 wrote TotalFrames=7192 / TotalSamples=5759353 but left the template's
DurV=5736 / DurA=4593388.  Two different lengths for the same clip -> EDIUS
rejected the project outright.  Now both come from one calculation.

Everything else that was wrong (all fixed and covered by tests)
---------------------------------------------------------------
1. INTEGER TYPE TAGS.  EDIUS tags its integers: SourceId, FileSize, Source/Id
   and ID are 8-byte "int64" fields, while lengths/positions are "blob"
   fields.  My writer was rewriting every number as "blob", corrupting the
   identity fields.  That is what produced
   "the supplied user buffer is not valid ... (0x800706f8)".
   Tags are now preserved.

2. CompareParam (24 bytes).  The file size sits in the LAST 8 bytes
   (little-endian 64-bit) — bytes 16..23.  I was writing it into bytes 12..15,
   which is an unrelated flags field.  Verified on 193/193 sources of your
   sample.  Fixed.

3. ClipGroupList (the v1 "recovered" dialog).  This list links each video clip
   to its audio clip by clip ID: 179 groups / 358 IDs in your sample.  I blank
   the timelines but the list still pointed at 358 clips that no longer
   existed.  It is now rebuilt from the clips actually written (or removed
   when nothing is linked — that is what your own empty sequence looks like).

4. MatchName is not a label — it is the name of the EDIUS importer plug-in
   ("Canopus Co., Ltd. Fragmented MP4 importer").  v2 overwrote it with
   "SyncForge media importer", a plug-in EDIUS does not have.  No longer
   touched.

5. Transition/effect placeholder clips.  Every sequence keeps one clip on the
   transition track and one on the effect track; both point at a "null" source
   (type 00).  In the full export I rebuilt the media list and dropped that
   source, leaving both placeholders dangling.  Any source a surviving clip
   refers to is now kept.

6. Conservative mode now makes your SyncForge sequence the ACTIVE one:
   ActiveTimelineSequenceGUID, the timeline window's CurrentSequence and its
   sequence list all point at it.  Before, EDIUS would have opened on one of
   the template's own timelines.

7. Track-trim warning printed once per track list instead of once per track.

Please test in this order
-------------------------
1) v3_conservative.ezp
   Your whole original project is still inside (all 43 sequences, all your
   media entries); only the SyncForge sequence's clip lists changed, our two
   media sources were appended (ids 281, 282) and the active sequence moved to
   ours.  Should open with NO warning at all.
   NOTE: if EDIUS asks about the other sequences' media (the template's own
   camera files) that is normal for this file — it is your full project.

2) v3_full.ezp
   The cleaned project: only the SyncForge sequence, template media/bin
   removed.  Should open normally.

What I need to hear
-------------------
- Does (1) open without any dialog?          <- the length-pair + tag fixes
- Does (2) open at all?                       <- the same fixes
- In either file, on the SyncForge sequence:
    * three V1 clips at 00:00:00;00 / 00:00:05;00 / 00:00:10;00
    * the two 3-second gaps are EMPTY
    * one audio clip on A1, 12 seconds, starting at 00:00:00;00
    * media CAM_A.mp4 / CAM_B.mp4 (they will show as "offline" unless you put
      files at C:\SyncForgeSample\CAM_A.mp4 and CAM_B.mp4 — that is expected
      and does NOT mean the project is broken)

The bytes changed since v2 are exactly: Src DurV/DurA + VIFO/AIFO totals,
integer tag types, CompareParam bytes 16..23, ClipGroupList, MatchName, the
kept "null" source, the active-sequence pointers and the report wording.
