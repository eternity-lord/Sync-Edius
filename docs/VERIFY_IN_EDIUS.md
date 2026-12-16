# Verify the export in EDIUS 9 — 5-minute checklist

**فارسی در پایان همین فایل** ↓

Run this **once** and the remaining unknowns in
[EZP_FORMAT.md §7](EZP_FORMAT.md#7-what-is-verified-vs-assumed-honest-summary)
become facts. Please report the result of every numbered line — "all fine" is a
valid answer, but *which* items were fine matters.

## 0. Prepare the files

```bash
# placeholders only (EDIUS shows the clips offline, still fine for checks 1-6)
python tools/make_selftest.py out/

# with two real clips on your machine (lengths in frames at 59.94):
python tools/make_selftest.py out/ \
    --media-a "D:\media\first.mp4"  --dur-a 5000 \
    --media-b "D:\media\second.mp4" --dur-b 5000
```

`--dur-*` matters: the test clips need in-points at 10 s / 20 s / 60 s, so each
file must be **longer than 62 seconds**. The exporter refuses to build a
timeline whose out-point runs past the stated length, rather than silently
clamping it.

Or from Python:

```python
from syncforge.timeline_model import build_selftest_doc
from syncforge.exporters.ezp import export_ezp
from syncforge.exporters.aaf import export_aaf
from syncforge.exporters.edl import export_edl

doc = build_selftest_doc()
export_ezp(doc, "out/selftest.ezp")
export_aaf(doc, "out/selftest.aaf")
export_edl(doc, "out/edl")
```

Two placeholder media files are referenced:
`C:\SyncForgeSample\CAM_A.mp4` and `C:\SyncForgeSample\CAM_B.mp4`.
**Any** two short clips work — copy them there under those names, or edit the
paths (`SourceMedia.path`) before exporting. If you do not have them, EDIUS
will still open the project and show the clips as offline; that is enough for
checks 1–6, and you need real media only for *check 7 (thumbnails)*.

## 1. Does it open at all?

`File ▸ Open Project` → `out\selftest.ezp`.

- [ ] Opens **without** an error dialog
- [ ] The sequence appears named **SyncForge Self Test** in the sequence list
- [ ] Project settings show **1920×1080, 59.94p, 48 kHz**

> If it fails: note the exact message. That alone identifies one of the blocking
> unknowns.

## 2. Are the positions right?

Select the sequence and look at the V1 track:

| clip | must start at | must end at |
|---|---|---|
| CAM_A.mp4 | `00:00:00;00` | `00:00:02;00` |
| CAM_B.mp4 | `00:00:05;00` | `00:00:07;00` |
| CAM_A.mp4 | `00:00:10;00` | `00:00:12;00` |

- [ ] Start timecodes match exactly
- [ ] **The two 3-second gaps are empty space** — not filled with black clips
- [ ] The gap duration is exactly `00:00:03;00` each (not 2 s, not 4 s)

This is the core test: it proves the Q14 `Start`/`End` encoding is what EDIUS
uses and that gaps need no filler clips.

## 3. In-points

Set the timeline cursor inside clip 1 (`00:00:00;00`) and read the source
timecode in the player window.

- [ ] Source in reads `00:00:10;00`
- [ ] Clip 2 source in reads `00:00:20;00`
- [ ] Clip 3 source in reads `00:01:00;00`

## 4. Track names and count

- [ ] Exactly **one** video track (`V1`) and **one** audio track (`A1`)
- [ ] Track headers read `V1` and `A1` (not `V`, `A`, or blank)
- [ ] The audio track carries a 12-second clip `00:00:00;00 → 00:00:12;00`

## 5. Media / bin

- [ ] The bin lists **only** `CAM_A.mp4` and `CAM_B.mp4` — no leftover files
      from the template project
- [ ] Each clip can be *restored* / relinked, and EDIUS reports the file as
      online once the media exists
- [ ] No "offline media" warnings for files you never added (if the template's
      media leaked into the project, we see it here)

## 6. Does it survive a save?

- [ ] `File ▸ Save As` → `resaved.ezp`, then close and reopen it
- [ ] Everything above still holds

This tests whether EDIUS re-normalises our IDs/fields on load (unknowns 1, 2, 6)
rather than silently repairing or discarding them.

## 7. Thumbnails, filter, linking (needs real media)

- [ ] Clip thumbnails render (not a black/blank box) — this is the
      `FilterList` layouter blob being reused correctly
- [ ] Selecting a clip shows no layouter distortion (should be 1:1, no crop)
- [ ] Audio and video of `CAM_A` are **linked** (moving one moves the other) —
      or note whether EDIUS left them independent

## 8. AAF and EDL

- [ ] `out\selftest.aaf` imports (`File ▸ Import ▸ AAF`) with the same three
      clips at the same timecodes
- [ ] `out\edl\syncforge_vV1.edl` imports with the same positions

If `.ezp` misbehaves but AAF/EDL are correct, we know the bug is in our `.ezp`
patching and not in the timeline model.

## What to send back

1. Which of the boxes above were checked, and which failed (with the exact
   error text or a screenshot).
2. `resaved.ezp` from step 6 — a real EDIUS-written file for our own timeline is
   the single most valuable artefact: it tells us how EDIUS itself encodes
   positions we chose, and closes the loop permanently.
3. The two samples requested in [EZP_FORMAT.md §8](EZP_FORMAT.md#the-extra-samples-we-need-from-you-minimum-2)
   if you can — they answer the ID-allocation question.

---

<a id="fa"></a>
## بررسی خروجی در EDIUS 9 — چک‌لیست پنج‌دقیقه‌ای

این مراحل را **یک‌بار** انجام دهید تا فرض‌های باقی‌مانده در
[EZP_FORMAT.md §7](EZP_FORMAT.md#7-what-is-verified-vs-assumed-honest-summary)
به واقعیت تبدیل شوند. لطفاً نتیجهٔ هر مورد شماره‌دار را گزارش کنید.

**۰. آماده‌سازی.** فایل‌های `out/selftest.ezp` و `out/selftest.aaf` را بسازید.
دو فایل رسانهٔ نمونه لازم است (`C:\SyncForgeSample\CAM_A.mp4` و `CAM_B.mp4`)؛
هر دو کلیپ کوتاهی کافی است. اگر این فایل‌ها نباشند، پروژه باز می‌شود ولی
کلیپ‌ها آفلاین نمایش داده می‌شوند — برای بررسی موارد ۱ تا ۶ کافی است.

**۱. آیا اصلاً باز می‌شود؟** پروژه را باز کنید؛ باید بدون خطا باز شود، سکانس
با نام **SyncForge Self Test** دیده شود و تنظیمات پروژه ۱۹۲۰×۱۰۸۰، ۵۹٫۹۴ و
۴۸ کیلوهرتز باشد.

**۲. آیا موقعیت‌ها درست‌اند؟** کلیپ‌های ترک V1 باید در `00:00:00;00`،
`00:00:05;00` و `00:00:10;00` شروع شوند و هر کدام ۲ ثانیه باشند.
**دو فاصلهٔ سه‌ثانیه‌ای باید فضای خالی باشد، نه کلیپ سیاه.** این مهم‌ترین
آزمون است.

**۳. نقطهٔ ورود.** نقطهٔ ورود کلیپ‌ها باید `00:00:10;00`، `00:00:20;00` و
`00:01:00;00` باشد.

**۴. نام و تعداد ترک‌ها.** دقیقاً یک ترک ویدیو (`V1`) و یک ترک صدا (`A1`) با
همین نام‌ها وجود داشته باشد و ترک صدا یک کلیپ ۱۲ ثانیه‌ای داشته باشد.

**۵. رسانه و سبد.** در سبد فقط `CAM_A.mp4` و `CAM_B.mp4` دیده شوند و هیچ فایل
باقی‌مانده‌ای از پروژهٔ قالب نباشد.

**۶. ذخیره و بازکردن دوباره.** فایل را با `Save As` ذخیره، ببندید و دوباره
باز کنید؛ همهٔ موارد بالا باید برقرار بمانند.

**۷. تصویر بندانگشتی و لینک (با رسانهٔ واقعی).** بندانگشتی کلیپ‌ها نمایش داده
شود، اعوجاج layouter نباشد و صدا و تصویر `CAM_A` به هم لینک باشند.

**۸. AAF و EDL.** فایل `selftest.aaf` و `syncforge_vV1.edl` با همان موقعیت‌ها
وارد شوند.

**چه چیزی بفرستید:** کدام موارد درست بودند و کدام نه (با متن دقیق خطا).
مهم‌ترین فایل، `resaved.ezp` از مرحلهٔ ۶ است: یک فایل واقعی که خود EDIUS برای
همین تایم‌لاین نوشته است، و چرخهٔ تأیید را برای همیشه می‌بندد.
 MD
cat > tools/make_selftest.py << 'PY'
#!/usr/bin/env python3
"""Write the export self-test project in all three formats.

    python tools/make_selftest.py [outdir]

Then follow docs/VERIFY_IN_EDIUS.md.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from syncforge.exporters.aaf import export_aaf  # noqa: E402
from syncforge.exporters.edl import export_edl  # noqa: E402
from syncforge.exporters.ezp import export_ezp  # noqa: E402
from syncforge.timeline_model import build_selftest_doc  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("outdir", nargs="?", default="out")
    args = ap.parse_args(argv)

    out = pathlib.Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)

    doc = build_selftest_doc()
    problems = doc.validate()
    if problems:
        print("timeline invalid:", problems, file=sys.stderr)
        return 1

    print(f"timeline: {doc.name}  {doc.fps} fps  {doc.sample_rate} Hz")
    for track in doc.tracks:
        for clip in track.clips:
            print(
                f"  {track.name:3s} {clip.media.name:12s} "
                f"start={clip.start_frame:5d} in={clip.in_frame:6d} dur={clip.duration:5d}"
            )

    epz = out / "selftest.ezp"
    report = export_ezp(doc, epz)
    print(f"\n[ok] {epz}  ({epz.stat().st_size} bytes)")
    print(f"     report: {epz}.report.txt")
    for line in report.verified:
        print(f"       [ok] {line}")
    for line in report.assumptions:
        print(f"       [!]  {line}")

    aaf = out / "selftest.aaf"
    export_aaf(doc, aaf)
    print(f"[ok] {aaf}  ({aaf.stat().st_size} bytes, read-back verified)")

    files = export_edl(doc, out / "edl")
    for f in sorted(files):
        print(f"[ok] {f}")

    print("\nNext: docs/VERIFY_IN_EDIUS.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY
.venv/bin/python tools/make_selftest.py /tmp/st && ls -la /tmp/st /tmp/st/edl

## Known limitations of this export (be aware before judging)

These are deliberate, documented choices — not bugs — but they must be checked
against your expectations in EDIUS:

* **The project contains only the SyncForge sequence.** The template's other
  42 sequences, its bin clips and its media list are removed, so nothing from
  the sample project (filenames, folder names, paths) can leak into your
  deliverable. If you expected to find the original wedding sequences inside
  `selftest.ezp`, they are intentionally not there.
* **Audio-only clips** are written by cloning a video clip record and switching
  its `Video` block to `Audio`. EDIUS may display these as video clips with a
  muted picture; check item 4 in the checklist above and report it.
* **Track count** is exactly the number of non-empty tracks in the timeline.
  Empty template tracks (V2, V3, A2–A4 in the sample) are removed.
* **Colour labels** (`ForeColor`/`BackColor`) are copied from the template and
  are **not** set per clip yet; clip colours arrive with the timeline-arrangement
  phase.
