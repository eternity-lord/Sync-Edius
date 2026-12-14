SyncForge v2 — fixes from your last test
========================================

Your three results told me exactly where the bugs were:

  repack_only.ezp            opened      -> ZIP container: FIXED, never touch it again
  selftest_conservative.ezp  "recovered" -> clip record: BUG FOUND AND FIXED
  selftest_full.ezp          rejected    -> project strip:  BUG FOUND AND FIXED

The conservative-mode bug
-------------------------
The clips were given media ids 281 and 282, and those ids WERE registered in
the media database -- but I read the id table back as a SIGNED number. An id of
128..255 stored in one byte (0x80 = 128) came back as -128, so every clip above
id 127 looked unresolved. That is why EDIUS said it could only recover part of
the file. Ids are unsigned; that is now fixed and covered by a test.

The full-export bug
-------------------
GraphicalUserInterface holds its own copy of the bin (all 415 template clips)
and the timeline window's sequence list. I stripped the real project but left
the GUI pointing at sequences and clips that no longer existed, which is what
produced 0x800706f8. The GUI is now repointed at the exported sequence.

Please test in this order
-------------------------
1) v2_conservative.ezp
   Your whole original project is still inside; only the clip lists changed.
   Should open WITHOUT the "recovered" warning, and show the SyncForge timeline
   with clips at 00:00:00;00 / 00:00:05;00 / 00:00:10;00.

2) v2_full.ezp
   The cleaned project: only the SyncForge sequence, your original media list
   and bin removed. Should open normally.

What I need to hear
-------------------
- Did (1) open without any warning?  <- the signed/unsigned fix
- Did (2) open at all?               <- the GUI-state fix
- In either file: are the two 3-second gaps EMPTY, and do the clip start
  timecodes read 00:00:00;00, 00:00:05;00, 00:00:10;00?

If (2) still fails I will narrow it further, but (1) opening cleanly would
already prove the clip records and positions are correct.
