## First public SyncForge Windows desktop beta

SyncForge converts supported **PluralEyes Final Cut Pro 7 XML** sync timelines into editable **EDIUS 9 `.ezp` projects**. To our knowledge, it is the first publicly released, purpose-built converter for this PluralEyes-to-EDIUS workflow.

### What it does

- Preserves supported clip timing, timeline gaps, track order and sections that PluralEyes left unsynchronized.
- Creates an EDIUS project without re-encoding or rendering source media.
- Validates input and reports unsupported timeline features instead of silently omitting them.
- Includes the Windows desktop app and animated branded interface.

### Important beta limits

- Tested subset: one 1920×1080 / 59.94 fps sequence, 48 kHz audio, local Windows media paths, 1–3 non-empty video tracks and up to four matching stereo pairs.
- Effects, transitions, overlaps, disabled clips/tracks, independent mono tracks and unsupported XML structures are rejected.
- This is a PluralEyes XML-to-project converter; it does not perform new synchronization and does not render a movie.
- Relink media in EDIUS if needed and review the conversion report and audio routing before production use.

The package is built on GitHub Actions for Windows. The automated test suite passes, but please report any GUI, relinking or EDIUS compatibility issue with the input type and the generated report (remove private file paths first).

## نخستین نسخهٔ عمومی دسکتاپ ویندوز

SyncForge زیرمجموعهٔ پشتیبانی‌شدهٔ XML خروجی PluralEyes را به پروژهٔ قابل‌ویرایش EDIUS 9 تبدیل می‌کند و جای کلیپ‌ها، فاصله‌های تایم‌لاین و بخش‌های سینک‌نشده را حفظ می‌کند. این برنامه موتور سینک صوتی نیست و فایل ویدیویی رندر نمی‌گیرد. محدودیت‌های نسخهٔ بتا و پیش از استفادهٔ نهایی، رسانه‌ها، مسیردهی صدا و گزارش تبدیل را بررسی کنید.
