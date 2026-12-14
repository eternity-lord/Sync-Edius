SyncForge v4 — the round-3 errors, fixed at the root
====================================================

What your tests told me (thank you — again, this is exactly what I needed):

  repack_only.ezp   (v1)  opened                    -> ZIP container is correct
  selftest_cons     (v1)  "recovered the file"      -> two bugs
  selftest_full     (v1)  0x800706f8                -> three bugs
  v2 conservative   (v2)  does not open at all      -> one bug (DurV/DurA pair)
  v2 full           (v2)  does not open at all      -> same bug
  v3 conservative   (v3)  opens WITH AN ERROR       -> clip record shape was wrong
  v3 full           (v3)  "data invalid", no open   -> same + companion structures

v4 found and fixed seven more structural errors, every one of them proven
against the 43 sequences of your own sample project.

THE BIG ONE (why v3 conservative opened with an error but not cleanly)
----------------------------------------------------------------------
Video clips and audio clips are DIFFERENT RECORD SHAPES.

  video clip  CLASS d22f1626…  BODY has  Video, FilterList, Deinterlace,
                                    FieldInterpolation, FreezeFrame, VideoMixer
  audio clip  CLASS fc9e0b54…  BODY has  Audio{Start,End,AudioChannelSequence,
                                    Channels}, AudioPan{Duration,KeyFrames}

In v1-v3 every audio clip was built by cloning the VIDEO record — so audio
tracks carried Video/FilterList/VideoMixer fields they must not have, and no
AudioPan at all.  Now each kind is cloned from its own prototype, and
AudioPan.BODY.Duration mirrors the clip's Duration (as in all 43 templates).
Audio clips have no Video/VideoMixer/FilterList fields at all.

THE OTHER SIX (all fixed, all covered by new tests)
---------------------------------------------------
1. VideoMixerList (the mixer pointer of every video clip).  A video track's
   BODY has a VideoMixerList with ONE mixer per clip, and each clip's
   VideoMixer/ID must resolve inside it.  We were randomising clip IDs after
   the mixers were copied, so every mixer pointer dangled (the video clip's
   VideoMixer no longer existed anywhere).  Now the list is rebuilt from the
   clips actually written — one fresh mixer each, ID/CLASS copied from the
   clip, In/Duration mirrored, Track{ID,CLASS} and ClipCount = 01.  Verified:
   every reference resolves.  Audio tracks have no VideoMixerList.

2. Track counts are structural.  I was "trimming" the template's 3 video / 4
   audio tracks down to the 1 / 1 we use.  That broke every companion that
   indexes tracks — the title-track list, the GUI track-state lists and the
   GUI mixer routing (TrackPatch) all kept pointing past the end of the list.
   In your sample project the title list length ALWAYS equals the video track
   count (2/2 x22, 3/3 x20, 4/4 x1) and all 707 TrackPatch rows index an
   existing track.  Now the template's track count is kept and surplus tracks
   are left as EMPTY tracks — the shape EDIUS itself writes for an unused
   track (no ClipList, no VideoMixerList; 98/108 video and 392/425 audio tracks
   in your sample are exactly that).

3. TimelineSequenceGUI.  Its AllTracks/TrackList lengths are now mirrored to
   the real lists (per-track ExpandMode/HeightType/... records kept), and the
   TrackPatch routes stay valid.

4. The sequence table in wedding.ews embeds a COPY of TimelineSequenceSettings
   (same ID/CLASS/BODY as the .epj).  In all 43 template sequences the copy is
   byte-identical to the .epj's own block.  We were updating only the .epj, so
   the table still said "Sequence1" while the sequence was named "SyncForge
   Self Test".  The copy is now refreshed too.

5. DiscBurner bookkeeping (AdditionalInformations, full export only).  Two
   binary blobs — DiscBurner_ChangeProjectID (43 pairs of GUIDs) and
   DiscBurner_ChangeTempID (15 x 43 pairs) — still named all 43 sequences,
   i.e. 42 sequences that no longer existed.  Now filtered down to the one
   sequence the project still contains (43 -> 1 pair, 645 -> 15).

6. Never leave an empty ClipList.  Your project has 122 ClipList nodes and
   none is empty: a track with no clips simply has no ClipList.  Where the
   export empties a bin folder it now removes the ClipList instead of writing
   an empty one, matching your file's own convention.

Please test in this order
-------------------------
1) v4_conservative.ezp
   Your whole original project is still inside (all 43 sequences, all media
   entries); only the SyncForge sequence's clip lists changed, our two media
   sources were appended (ids 281, 282) and the active sequence moved to ours.
   The report has NO warnings.  Should open cleanly.
   NOTE: if EDIUS asks about the other sequences' media (your own camera
   files) that is normal for this file — it is your full project.

2) v4_full.ezp
   The cleaned project: only the SyncForge sequence, template media/bin
   removed, DiscBurner references pruned.  Should open normally.

What I need to hear
-------------------
- Does (1) open WITHOUT any error dialog now?   <- clip shape + mixers + tracks
- Does (2) open at all?                          <- same + DiscBurner prune
- In either file, on the SyncForge sequence:
    * three V1 clips at 00:00:00;00 / 00:00:05;00 / 00:00:10;00
    * the two 3-second gaps are EMPTY
    * one audio clip on A1, 12 seconds, starting at 00:00:00;00
    * media CAM_A.mp4 / CAM_B.mp4 (they will show as "offline" unless you put
      files at C:\SyncForgeSample\CAM_A.mp4 and CAM_B.mp4 — that is expected
      and does NOT mean the project is broken)
- If it still errors, the exact dialog text (and whether it is (1) or (2)).

The bytes changed since v3 are exactly: audio clip record shape (CLASS
fc9e0b54…, Audio+AudioPan, no video fields), VideoMixerList rebuilt per clip,
track count left at the template's 3/4 with surplus tracks emptied, GUI track
lists + TrackPatch aligned, the table's TimelineSequenceSettings mirror, the
DiscBurner blobs pruned (full only), and emptied ClipLists removed instead of
zero-length.
