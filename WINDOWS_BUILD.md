# SyncForge for Windows — beta

**Download:** [SyncForge v0.2.0-beta.1](https://github.com/eternity-lord/Sync-Edius/releases/download/v0.2.0-beta.1/SyncForge.exe)

SyncForge converts the tested PluralEyes Final Cut Pro 7 XML subset into an
EDIUS 9 EZP project. It preserves the timeline produced by PluralEyes; it does
not perform syncing itself or render a movie.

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
- The converter has been compared against two user-provided PluralEyes projects;
  their EZP outputs were reported to open in EDIUS. The refreshed animated GUI
  still needs a manual launch check on Windows, and arbitrary XMLs are not
  validated. Check media relinking, audio routing and trims before production.

## Build on Windows

Install Python 3.11 (including Tcl/Tk) and Git, then in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed --name SyncForge `
  --icon assets/syncforge.ico `
  --add-data "samples/wedding.ezp;samples" `
  --add-data "assets/syncforge-logo.png;assets" `
  --add-data "assets/syncforge-splash.gif;assets" `
  --add-data "assets/brand-pluraleeyes.png;assets" `
  --add-data "assets/brand-edius.png;assets" `
  app.py
```

The file is `dist\SyncForge.exe`. GitHub Actions runs tests and builds the Windows
executable for pushes, pull requests, and manual workflow runs. Builds are
uploaded as workflow artifacts. To refresh the executable attached to the
existing v0.2.0-beta.1 release, run **Build Windows app** manually on `main`
or the active release branch and enable `publish_release`. The publish job
replaces the previous `SyncForge.exe` with the executable built in that run.
