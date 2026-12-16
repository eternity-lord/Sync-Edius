# SyncForge — PluralEyes XML to EDIUS 9 Converter

**Sync EDIUS · PluralEyes-to-EDIUS EZP converter for Windows**

SyncForge converts supported **PluralEyes Final Cut Pro 7 XML** sync timelines into native **EDIUS 9 `.ezp` projects**. It keeps PluralEyes' clip timing—including timeline gaps and sections left unsynchronized—so you can continue editing in EDIUS without rebuilding the timeline by hand.

> **To our knowledge, SyncForge is the first publicly released, purpose-built converter for PluralEyes XML → EDIUS EZP.** This describes the dedicated conversion tool; it is not a new audio-sync engine or a replacement for EDIUS rendering.

- **Preserves** supported clip positions, timeline gaps, track order, and unsynchronized sections.
- **Creates** an EDIUS project; it does not re-encode or render your source media.
- **Validates** the supported XML subset and reports unsupported input instead of silently claiming a complete conversion.
- **Runs** as a simple Windows desktop app; no Python installation is needed for the packaged executable.

## Download and convert

**[Download SyncForge for Windows — v0.2.0-beta.1](https://github.com/eternity-lord/Sync-Edius/releases/download/v0.2.0-beta.1/SyncForge.exe)** · [Release notes](https://github.com/eternity-lord/Sync-Edius/releases/tag/v0.2.0-beta.1)

1. Open SyncForge and select the XML exported by PluralEyes.
2. Choose where to save the EDIUS `.ezp` project and start conversion.
3. Open the project in EDIUS 9, relink media if prompted, and review the conversion report before continuing your edit.

**Important:** SyncForge converts PluralEyes' existing sync decisions; it does not synchronize audio itself. It creates an editable project, not a rendered video file.

## Supported input and beta limits

The first release targets the tested PluralEyes **Final Cut Pro 7 `xmeml` XML** subset:

- 1920×1080, 59.94 fps (60000/1001), 48 kHz audio, and local Windows drive paths.
- One sequence, 1–3 non-empty video tracks, and up to four matching stereo audio pairs.
- Unsupported frame sizes/rates, effects, transitions, overlaps, disabled clips/tracks, independent mono tracks, and incompatible audio pairs are rejected.

This is an early beta, not a promise that every PluralEyes XML or EDIUS project is supported. If source and timeline lengths differ by one frame, the converter uses the timeline duration and notes the approximation. Check media relinking, audio routing, trims, and the report in EDIUS before using a converted project in production. More detail: [Windows beta notes](WINDOWS_BUILD.md).

## Build from source / run tests

Requires Python 3.11; on Windows, install Python with Tcl/Tk for the desktop UI.

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install numpy scipy pyaaf2 pytest
python app.py
python -m pytest tests -q
```

The project also contains command-line EDIUS project, AAF, and CMX 3600 EDL tools. See [the EDIUS verification checklist](docs/VERIFY_IN_EDIUS.md) and [format notes](docs/EZP_FORMAT.md). GitHub Actions runs the tests and builds the Windows executable from source.

---

## فارسی

**SyncForge — مبدل PluralEyes به EDIUS؛ کانورتر XML پلورال‌ایز به پروژهٔ EZP ادیوس برای ویندوز.**

SyncForge تایم‌لاین سینک‌شدهٔ خروجی **PluralEyes (فرمت XML سازگار با Final Cut Pro 7)** را به پروژهٔ قابل‌ویرایش **EDIUS 9** تبدیل می‌کند. جای کلیپ‌ها، فاصله‌های خالی تایم‌لاین و بخش‌هایی را که PluralEyes سینک نکرده حفظ می‌کند تا لازم نباشد چیدمان را دوباره دستی بسازی.

> **تا جایی که جست‌وجوی فعلی ما در پروژه‌های عمومی نشان می‌دهد، SyncForge نخستین کانورتر اختصاصیِ منتشرشده برای تبدیل مستقیم PluralEyes XML به EDIUS EZP است.** این ادعا دربارهٔ ابزار تبدیل است؛ SyncForge موتور سینک صوتی جدید یا جایگزین رندر خود EDIUS نیست.

- جای کلیپ‌ها، فاصله‌های تایم‌لاین، ترتیب ترک‌ها و بخش‌های سینک‌نشدهٔ پشتیبانی‌شده را حفظ می‌کند.
- پروژهٔ EDIUS می‌سازد؛ فایل‌های ویدیو و صدا را رندر، تبدیل یا دوباره فشرده نمی‌کند.
- ورودی خارج از محدودهٔ پشتیبانی را گزارش می‌کند و به‌جای اعلام موفقیتِ ناقص، آن را رد می‌کند.
- نسخهٔ exe روی ویندوز اجرا می‌شود و برای آن نیازی به نصب Python نیست.

### دانلود و تبدیل

**[دانلود SyncForge برای ویندوز — نسخهٔ v0.2.0-beta.1](https://github.com/eternity-lord/Sync-Edius/releases/download/v0.2.0-beta.1/SyncForge.exe)** · [توضیحات انتشار](https://github.com/eternity-lord/Sync-Edius/releases/tag/v0.2.0-beta.1)

۱. فایل XML خروجی PluralEyes را در SyncForge انتخاب کن.
۲. مسیر ذخیرهٔ پروژهٔ EDIUS با پسوند `.ezp` را مشخص و تبدیل را شروع کن.
۳. پروژه را در EDIUS 9 باز کن؛ در صورت درخواست رسانه‌ها را relink کن و گزارش تبدیل را بررسی کن.

**نکته:** SyncForge تصمیم‌های سینک موجود در PluralEyes را منتقل می‌کند و خودش صدا را سینک نمی‌کند. خروجی آن پروژهٔ قابل‌ویرایش است، نه ویدیوی رندرشده.

### محدودهٔ نسخهٔ بتا

این نسخه برای زیرمجموعهٔ آزمایش‌شدهٔ **PluralEyes XML با ساختار Final Cut Pro 7 (`xmeml`)** ساخته شده است:

- تصویر ۱۹۲۰×۱۰۸۰، نرخ ۵۹٫۹۴ فریم (60000/1001)، صدای ۴۸ کیلوهرتز و مسیر محلی درایو ویندوز.
- یک سکانس، ۱ تا ۳ ترک ویدیوی غیرخالی و حداکثر ۴ جفت استریوی منطبق.
- اندازه/نرخ فریم پشتیبانی‌نشده، افکت، ترنزیشن، هم‌پوشانی، کلیپ یا ترک غیرفعال، صدای مونو مستقل و جفت صوتی ناسازگار پذیرفته نمی‌شوند.

این نسخهٔ اولیهٔ بتاست؛ پشتیبانی از تمام XMLها یا تمام پروژه‌های EDIUS تضمین نشده است. اگر طول منبع و تایم‌لاین یک فریم تفاوت داشته باشند، مدت تایم‌لاین استفاده و این تقریب در گزارش ثبت می‌شود. پیش از استفادهٔ نهایی، اتصال رسانه‌ها، مسیردهی صدا، برش‌ها و گزارش را داخل EDIUS بررسی کن. جزئیات بیشتر در [راهنمای ساخت و محدودیت‌های ویندوز](WINDOWS_BUILD.md) است.

### اجرای سورس و تست‌ها

به Python 3.11 نیاز است؛ برای اجرای رابط در ویندوز، Python را به‌همراه Tcl/Tk نصب کن.

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install numpy scipy pyaaf2 pytest
python app.py
python -m pytest tests -q
```

مخزن ابزارهای خط فرمان برای پروژهٔ EDIUS، خروجی AAF و CMX 3600 EDL را هم دارد. برای جزئیات به [چک‌لیست بررسی در EDIUS](docs/VERIFY_IN_EDIUS.md) و [یادداشت‌های فرمت](docs/EZP_FORMAT.md) مراجعه کن.
