# SyncForge

**English** · [فارسی](#فارسی)

Multi-camera sync for **EDIUS 9** on Windows 10/11 — audio-waveform syncing and
timeline export, built for ordinary laptops (no GPU, ~2 GB RAM for 2-hour clips).

> **Phase 1 status:** format analysis + exporters. The sync engine, UI and
> packaging arrive in phases 2–5 (see [Roadmap](#roadmap)).
> The `.ezp` writer is *template + patch* and self-verifies, but has **not yet
> been opened in EDIUS by us** — see [docs/VERIFY_IN_EDIUS.md](docs/VERIFY_IN_EDIUS.md).

---

## What works today

| Component | State |
|---|---|
| `.ezp` container + node codec | ✅ byte-exact round-trip of **44/44** streams in the sample |
| `docs/EZP_FORMAT.md` | ✅ container, node encoding, project settings, tracks, clips, media DB |
| EDIUS `.ezp` writer | ✅ **template + patch**, positions/gaps **exact**, media DB rewritten |
| AAF writer | ✅ `pyaaf2`, read-back verified (video + audio slots, fillers) |
| CMX 3600 EDL writer | ✅ per track, drop-frame aware, self-validating |
| Timecode (23.976–59.94, drop-frame) | ✅ unit-tested incl. 10-minute boundary |
| Export self-test project | ✅ 3 clips with known offsets, human-checkable in EDIUS |
| 2-hour timelines | ✅ positions past 32 bits round-trip in tests (EDIUS validation pending); field widening is reported |
| Persian / non-ASCII paths | ✅ round-tripped (a likely case on your machine) |
| Sync engine | ⬜ phase 2 |
| UI | ⬜ phase 4 |

### The one format fact that mattered

EDIUS stores a clip's timeline position as an **absolute Q14 fixed-point frame
number** in `Clip/BODY/Video|Audio/Start` (`value / 16384` = frames), with
`End` the matching out-point. Gaps are legal. Verified on 748 clips:

```
741  End - Start == Duration * 16384
  7  End - Start <  Duration * 16384   (clip trimmed on the timeline)
 46  Start != 0                        (clips not starting at 00:00:00:00)
  9  sub-frame offsets
```

So a timeline can be reconstructed exactly instead of being approximated by
filler clips. `tools/ezp_analyze.py` reproduces every number from the sample.

---

## Quick start

```bash
python -m venv .venv
.venv/bin/pip install numpy scipy pyaaf2 pytest     # Windows: .venv\Scripts\pip
python -m pytest tests -q                            # 62 tests
python tools/ezp_analyze.py                          # re-derive the format facts
```

Export the self-test project to all three formats:

```python
from syncforge.timeline_model import build_selftest_doc
from syncforge.exporters.ezp import export_ezp
from syncforge.exporters.aaf import export_aaf
from syncforge.exporters.edl import export_edl

doc = build_selftest_doc()                 # 59.94 fps, 48 kHz
export_ezp(doc, "selftest.ezp")            # + selftest.ezp.report.txt
export_aaf(doc, "selftest.aaf")
export_edl(doc, "edl/")                    # syncforge_vV1.edl, syncforge_aA1.edl, _index.txt
```

Then follow [docs/VERIFY_IN_EDIUS.md](docs/VERIFY_IN_EDIUS.md) — it is a
5-minute checklist that converts the remaining assumptions into facts.

### Self-test timeline (check these by eye)

| Track | Clip | Timeline start | Source in | Length |
|---|---|---|---|---|
| V1 | CAM_A.mp4 | `00:00:00;00` | `00:00:10;00` | 2 s |
| V1 | CAM_B.mp4 | `00:00:05;00` | `00:00:20;00` | 2 s |
| V1 | CAM_A.mp4 | `00:00:10;00` | `00:01:00;00` | 2 s |
| A1 | CAM_A.mp4 | `00:00:00;00` | `00:00:10;00` | 12 s |

Three-second gaps between the V1 clips must appear as **empty space**, not as
black clips.

---

## Export formats

**EDIUS Project (`.ezp`)** — the primary format, **template + patch**: it opens a
template project you already made in EDIUS (`samples/wedding.ezp` is the
default), keeps every structure it does not understand byte-for-byte, rewrites
only the clip lists, positions and the media database, then re-parses its own
output. It always writes a `.report.txt` listing what it verified and which
assumptions it used. Because parts of the format are still unproven it is
honest to call this *beta* until you run the checklist.

**AAF** — the safe fallback; standards-based, verified by reading the file back.

**CMX 3600 EDL** — one `.edl` per track plus an index. Best for a
quick sanity check in any NLE.

---

## Roadmap

1. **Phase 1 (this commit)** — `.ezp` analysis, `.ezp`/AAF/EDL exporters, self-test, docs.
2. **Phase 2** — sync engine: streamed FFmpeg decode, GCC-PHAT + log-mel
   cross-check, confidence, drift fit, global least-squares solve, `docs/ACCURACY.md`.
3. **Phase 3** — timeline arrangement (camera→track mapping, master audio, gaps).
4. **Phase 4** — PySide6 UI (drag & drop, confidence colours, waveform nudge, RTL fa/en).
5. **Phase 5** — PyInstaller build + release zip.

---

## Repository layout

```
syncforge/
  formats/ezpcodec.py     tagged-tree codec (byte-exact)
  formats/ezp.py          project reader (settings, sequences, media, bins)
  timeline_model.py       TimelineDoc/SourceMedia/clip model + timecode + self-test
  exporters/ezp.py        EDIUS template+patch writer
  exporters/aaf.py        AAF writer (pyaaf2) + read-back verifier
  exporters/edl.py        CMX 3600 per-track writer + validator
docs/EZP_FORMAT.md        the format specification (verified/inferred/unknown)
docs/VERIFY_IN_EDIUS.md   the checklist to run in EDIUS 9
tools/ezp_dump.py         dump any .ezp/.epj as a tree
tools/ezp_analyze.py      re-derive every format statistic from the sample
tests/                    62 tests: codec, timecode, all three exporters,
                          2 h timelines, non-ASCII paths, template-leak guards
samples/wedding.ezp       the reference sample project
```

---

<a id="فارسی"></a>
## فارسی

**SyncForge** — همگام‌سازی چند دوربینه برای **EDIUS 9** روی ویندوز ۱۰/۱۱.
همگام‌سازی بر پایهٔ شکل موج صدا و خروجی تایم‌لاین، برای لپ‌تاپ‌های معمولی
(بدون کارت گرافیک، حدود ۲ گیگابایت رم برای کلیپ‌های دو ساعته).

> **وضعیت فاز ۱:** تحلیل فرمت و خروجی‌گیرها آماده است. موتور همگام‌سازی و رابط
> کاربری در فازهای ۲ تا ۵ اضافه می‌شوند.
> نویسندهٔ `.ezp` از روش **قالب + وصله** استفاده می‌کند و خروجی خودش را
> بازبینی می‌کند، اما **هنوز در EDIUS باز نشده است** —
> [docs/VERIFY_IN_EDIUS.md](docs/VERIFY_IN_EDIUS.md) را ببینید.

### چه چیزی امروز کار می‌کند

| بخش | وضعیت |
|---|---|
| کدک گره‌های `.ezp` | ✅ بازخوانی و بازنویسی بایت‌به‌بایتِ **۴۴ از ۴۴** جریان نمونه |
| `docs/EZP_FORMAT.md` | ✅ ساختار فایل، تنظیمات پروژه، ترک‌ها، کلیپ‌ها، پایگاه رسانه |
| نویسندهٔ `.ezp` | ✅ قالب + وصله، **موقعیت و فاصله‌ها دقیق**، پایگاه رسانه بازنویسی می‌شود |
| خروجی AAF | ✅ با `pyaaf2`، بازخوانی و تأیید شده |
| خروجی EDL (CMX 3600) | ✅ برای هر ترک، با پشتیبانی drop-frame |
| تایم‌کد ۲۳.۹۷۶ تا ۵۹.۹۴ | ✅ تست‌شده، شامل مرز ده‌دقیقه‌ای |
| پروژهٔ خودآزمون | ✅ سه کلیپ با جابه‌جایی مشخص برای بررسی چشمی |
| تایم‌لاین دو ساعته | ✅ موقعیت‌های بیش از ۳۲ بیت بررسی شد |
| مسیرهای فارسی | ✅ رفت‌وبرگشت کامل (مورد انتظار روی سیستم شما) |
| موتور همگام‌سازی | ⬜ فاز ۲ |
| رابط کاربری | ⬜ فاز ۴ |

### مهم‌ترین کشف فرمت

EDIUS موقعیت هر کلیپ روی تایم‌لاین را به‌صورت **عدد مطلق فریم با دقت Q14**
در `Clip/BODY/Video|Audio/Start` ذخیره می‌کند (`مقدار ÷ ۱۶۳۸۴` = شمارهٔ فریم)
و `End` نیز نقطهٔ پایان همان کلیپ است. فاصله‌ها مجازند. این موضوع روی ۷۴۸
کلیپ بررسی شد:

- ۷۴۱ کلیپ: `End - Start == Duration × 16384`
- ۷ کلیپ: `End - Start < Duration × 16384` (کلیپ روی تایم‌لاین بریده شده)
- ۴۶ کلیپ با `Start` مخالف صفر
- ۹ کلیپ با جابه‌جایی زیر-فریمی

یعنی می‌توان تایم‌لاین را دقیق بازسازی کرد، بدون نیاز به کلیپ‌های پرکننده.

### شروع سریع

```bash
python -m venv .venv
.venv/bin/pip install numpy scipy pyaaf2 pytest
python -m pytest tests -q          # ۶۲ تست
python tools/ezp_analyze.py        # بازتولید آمار فرمت از نمونه
```

نمونهٔ خودآزمون را به هر سه قالب خروجی بگیرید و سپس
[docs/VERIFY_IN_EDIUS.md](docs/VERIFY_IN_EDIUS.md) را اجرا کنید: یک چک‌لیست
پنج‌دقیقه‌ای که فرض‌های باقی‌مانده را به واقعیت تبدیل می‌کند.

| ترک | کلیپ | شروع در تایم‌لاین | نقطهٔ ورود | طول |
|---|---|---|---|---|
| V1 | CAM_A.mp4 | `00:00:00;00` | `00:00:10;00` | ۲ ثانیه |
| V1 | CAM_B.mp4 | `00:00:05;00` | `00:00:20;00` | ۲ ثانیه |
| V1 | CAM_A.mp4 | `00:00:10;00` | `00:01:00;00` | ۲ ثانیه |
| A1 | CAM_A.mp4 | `00:00:00;00` | `00:00:10;00` | ۱۲ ثانیه |

فاصلهٔ سه‌ثانیه‌ای بین کلیپ‌های V1 باید **فضای خالی** باشد، نه کلیپ سیاه.

### خروجی‌ها

- **EDIUS Project (`.ezp`)** — قالب اصلی، بر پایهٔ «قالب + وصله». یک فایل
  `.report.txt` در کنار خروجی نوشته می‌شود که می‌گوید چه چیزی تأیید شده و چه
  فرضیاتی به کار رفته است.
- **AAF** — مسیر مطمئن و استاندارد؛ خروجی دوباره خوانده و بررسی می‌شود.
- **EDL (CMX 3600)** — یک فایل برای هر ترک به‌همراه فهرست.

### نقشهٔ راه

۱. فاز ۱ (همین نسخه): تحلیل `.ezp`، خروجی‌های `.ezp`/AAF/EDL، خودآزمون، مستندات.
۲. فاز ۲: موتور همگام‌سازی (GCC-PHAT و بررسی متقابل log-mel، اطمینان، رانش، حل سراسری).
۳. فاز ۳: چیدمان تایم‌لاین (نگاشت دوربین به ترک، صدای مرجع، فاصله‌های طبیعی).
۴. فاز ۴: رابط کاربری PySide6 (کشیدن و رها کردن، رنگ اطمینان، تنظیم دقیق، راست‌به‌چپ).
۵. فاز ۵: بسته‌بندی با PyInstaller و انتشار فایل zip.
