EXPERIMENTAL: v5 timeline mapping needs EDIUS verification; source in/out and audio playback are not yet confirmed. Use a disposable project. Template metadata may remain.

# Phase 1 export self-test files

Download the whole package as one file: **[syncforge-selftest.zip](syncforge-selftest.zip)**

| File | What it is |
|---|---|
| `selftest.ezp` | **open this in EDIUS 9** |
| `selftest.aaf` | the same timeline as AAF (fallback cross-check) |
| `edl/syncforge_vV1.edl`, `edl/syncforge_aA1.edl` | the same timeline as CMX 3600 EDL |
| `selftest.ezp.report.txt` | what the exporter verified and what it assumed |
| [`README_FIRST.txt`](README_FIRST.txt) | start here |
| [`../docs/VERIFY_IN_EDIUS.md`](../docs/VERIFY_IN_EDIUS.md) | the checklist (English + فارسی) |

## The timeline you should see in EDIUS

| Track | Clip | Starts | Source in | Length |
|---|---|---|---|---|
| V1 | CAM_A.mp4 | `00:00:00;00` | `00:00:10;00` | 2 s |
| V1 | CAM_B.mp4 | `00:00:05;00` | `00:00:20;00` | 2 s |
| V1 | CAM_A.mp4 | `00:00:10;00` | `00:01:00;00` | 2 s |
| A1 | CAM_A.mp4 | `00:00:00;00` | `00:00:10;00` | 12 s |

The two 3-second gaps must show as **empty space**, not black clips. That is the
single most important check.

## Regenerating with your own media

The media paths are placeholders (`C:\SyncForgeSample\CAM_A.mp4`). Without them
EDIUS shows the clips offline, which is fine for checklist items 1–6. To test
with real footage, both clips must be longer than 62 seconds:

```bash
python tools/make_selftest.py out/ \
    --media-a "D:\media\first.mp4"  --dur-a 5000 \
    --media-b "D:\media\second.mp4" --dur-b 5000
```
