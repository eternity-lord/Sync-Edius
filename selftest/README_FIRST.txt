EXPERIMENTAL: v5 timeline mapping needs EDIUS verification; source in/out and audio playback are not yet confirmed. Use a disposable project. Template metadata may remain.

SyncForge — Phase 1 export self-test
====================================

Files in this zip
-----------------
selftest.ezp            The EDIUS 9 project to open in EDIUS.
selftest.aaf            The same timeline as AAF (fallback / cross-check).
edl/syncforge_vV1.edl   Video track as CMX 3600 EDL.
edl/syncforge_aA1.edl   Audio track as CMX 3600 EDL.
edl/syncforge_index.txt Index of the EDL files.
selftest.ezp.report.txt What the exporter verified, and what it assumed.
VERIFY_IN_EDIUS.md      The checklist to run (English + Persian).

How to test
-----------
1. Open selftest.ezp in EDIUS 9.
2. Read VERIFY_IN_EDIUS.md and check the items.

The timeline you should see
---------------------------
V1: CAM_A.mp4  starts 00:00:00;00  (2 s)
V1: CAM_B.mp4  starts 00:00:05;00  (2 s)   <- 3 s gap before this clip
V1: CAM_A.mp4  starts 00:00:10;00  (2 s)   <- 3 s gap before this clip
A1: CAM_A.mp4  starts 00:00:00;00  (12 s)

The gaps must appear as EMPTY SPACE, not as black clips. That is the single
most important thing to check.

The two media files are placeholders (C:\SyncForgeSample\CAM_A.mp4 and
CAM_B.mp4). Without them EDIUS will show the clips as offline, which is fine
for checks 1-6 of the checklist. To test with your own footage, copy two clips
longer than 62 seconds to those paths, or regenerate the project:

    python tools/make_selftest.py out/ --media-a "D:\...\a.mp4" --dur-a 5000 \
                                      --media-b "D:\...\b.mp4" --dur-b 5000

What to send back
-----------------
- Which checklist items passed and which failed (exact error text if any).
- resaved.ezp -- save the project in EDIUS, close it, reopen it, then send
  that file. It is the most useful single artefact, because it shows how
  EDIUS itself encodes the same timeline.

This is Phase 1 of 5. The sync engine, UI and installer arrive in later phases.
