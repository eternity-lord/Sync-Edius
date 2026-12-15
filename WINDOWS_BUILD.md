# SyncForge Windows beta

SyncForge converts the tested PluralEyes Final Cut Pro 7 XML subset into an
EDIUS EZP project. It does not perform syncing itself.

## Known limitations

- 59.94 fps NTSC, 1920×1080, 48 kHz, local Windows drive paths.
- One sequence, 1–3 nonempty video tracks, at most 4 nonempty stereo pairs.
  Audio must be adjacent channel 1/channel 2 tracks with identical clips.
- Unsupported rates, effects, transitions, disabled clips/tracks, overlaps,
  independent mono tracks and incompatible stereo pairs are rejected.
- If source and timeline ranges differ by one frame, timeline length is used
  and the conversion notes explain the approximation. Clip links are not
  preserved. Review the output and audio channels in EDIUS.
- It preserves the original paths and may require relinking. It uses the sample
  project as a template, so template project metadata may remain. Do not share
  output without reviewing that metadata.
- The user's single example was tested in EDIUS, but arbitrary input and the
  executable itself have not been validated on Windows. Use disposable copies.

## Build on Windows

Install Python 3.11 (including Tcl/Tk) and Git, then in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed --name SyncForge --add-data "samples/wedding.ezp;samples" app.py
```

The file is `dist\SyncForge.exe`. GitHub Actions also builds it on Windows and
uploads an artifact named `SyncForge-Windows` when the workflow can run.
