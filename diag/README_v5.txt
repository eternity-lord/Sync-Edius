SyncForge v5 — experimental timeline placement correction
==========================================================

EDIUS opened both v4 projects, but video gaps were wrong. In two projects
saved by the user after moving clips, BODY/In and the mixer In changed by the
movement, while Video/Start and End did not. V5 writes timeline position to
BODY/In and mirrors it in VideoMixer/BODY/In.

IMPORTANT: Source in/out is now written to Video/Audio Start/End (Q14). This
is a hypothesis; it has NOT been verified with online media or audio playback.
The two saved projects only demonstrate movement of video clips, not trimming.
Please use disposable copies, not production projects. The sample template
contains original project metadata; neither mode is a privacy scrubber.

Test v5_full.ezp first, then v5_conservative.ezp. Check whether both open
without an error and whether video clips are at 0, 5 and 10 seconds with
3-second gaps, and the audio clip starts at zero and lasts 12 seconds.
The sample media will be offline unless the paths are supplied locally. If
using online media, also verify which source frames and audio are played.
Please send a screenshot including the time ruler and the exact error if any.
