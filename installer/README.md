# installer/

Builds the Windows installer `PriceChangeExplainer-Setup-<version>.exe`. Full steps are in `DEVELOPING.md`.

| File | What it does |
| --- | --- |
| `build.ps1` | Runs the tests, bundles Python and the app with PyInstaller, checks that no key / `.env` / real data is inside, then runs Inno Setup |
| `PriceChangeExplainer.spec` | PyInstaller recipe: starts from `src/launcher.py`; adds Streamlit's web files, `src/*.py`, `prompts/` and `sample_data/` |
| `PriceChangeExplainer.iss` | Inno Setup script: per-user install (no admin), Start menu and desktop shortcuts, read-only sample data, uninstaller that asks "Also remove my data?" (default No) |

Quick build (Windows, Python 3.12 64-bit and Inno Setup 6 installed):

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 1.0.0
```

Or push a tag (`git tag v1.0.0; git push origin v1.0.0`): `.github/workflows/release.yml` builds it on GitHub and
attaches it to the release.

What is **not** inside: any API key, `.env`, tests, `config/holdout.json`, the evaluation scripts, and the full legacy data.
The user's settings are written at first run to `%APPDATA%\PriceChangeExplainer\settings.json`.
