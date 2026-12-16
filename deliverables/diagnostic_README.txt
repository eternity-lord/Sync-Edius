PluralEyes EDIUS diagnostic files — not the finished sync
=========================================================
The original full export produced EDIUS "data invalid". These are experiments
to narrow down the cause; none is known to open in EDIUS yet.

1. diag1_short.ezp: one short original source on one video and one audio track.
2. diag2_long.ezp: one long original source on one video and one audio track.
3. diag3_two_tracks.ezp: two original sources on two video and two audio tracks.
4. diag4_full_conservative.ezp: the complete sync, retaining the template project
   and its other sequences. This file contains the original template metadata.

The first three files deliberately move their selected clips to timeline zero;
they are NOT the original synced timeline. diag4 retains the XML timeline, but
is only a diagnostic. The source XML's four mono audio tracks are represented as
two stereo tracks. Original file paths are preserved and might require relinking.

Please report whether each opens, and the exact text of any error. Do not use
these files for production; use disposable copies of your project and media.
