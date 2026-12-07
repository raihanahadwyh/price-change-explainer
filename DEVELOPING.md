# Developing

## Get the code

```powershell
git clone https://github.com/raihanahadwyh/price-change-explainer.git
cd price-change-explainer
```

To suggest a change to someone else's copy: fork it on GitHub, clone your fork, and open a pull request.

## Run it from source (Windows PowerShell)

Needs **Python 3.12 (64-bit)**. Users do not need any of this; they use the installer.

1. Copy the settings template and fill in your key. Never share or commit this file:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

2. Install the packages and start the app:

   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python src\launcher.py
   ```

   Your browser opens at **http://127.0.0.1:8501** (the next free port if 8501 is busy).
   `streamlit run src\app.py` also works.

3. Point it at the data. Either set `EXPORTS_DIR` and `COMPANY_FILES_DIR` in `.env` to the legacy system's
   `exports` and `company_files` folders, or set `USE_SAMPLE_DATA=1` to use `sample_data/`. Without these, the
   first-run screen asks for them.

Settings are read from environment variables (and `.env`) first, then from `%APPDATA%\PriceChangeExplainer\settings.json`
(written by the first-run screen). Delete `.env` to see the first-run screen as a user would.

## Run the steps one by one (command line)

```powershell
python src\clean_sap_exports.py  "<exports folder>"       data\clean
python src\clean_company_files.py "<company files folder>" data\clean
python src\compare.py data\clean data\compare --product 200001
python src\explain.py data\clean data\compare 200001           # add --no-ai to skip the AI
```

## Tests

```powershell
python -m pytest tests -q
```

They build their own data from `sample_data/` in a temporary folder and use a stand-in model (`LLM_PROVIDER=fake`),
so they need no key, no real data and cost nothing.

## Evaluation and cost estimate

```powershell
python src\evaluate.py --models gpt-6-luna,gpt-4.1-mini,none --prices "gpt-6-luna=0.10/0.50;gpt-4.1-mini=0.40/1.60"
python src\cost_report.py --model gpt-6-luna --price-in 0.10 --price-out 0.50 --pricing-url https://developers.openai.com/api/docs/pricing --price-date 2026-12-07 --questions-per-month 60
```

`evaluate.py` scores both models against the hand-checked answer key `submission/test_set.jsonl` (including a
prompt-injection test it sets up in a copy of the files) and rewrites the tables in `submission/evaluation.md`; the
sections written by hand are kept. Held-out products (`config/holdout.json`) are hidden everywhere else unless
`EVAL_MODE=1`.

## Sample data

`sample_data/` is cut from the full legacy files by a script, never edited by hand:

```powershell
python sample_data\make_sample.py "<exports folder>" "<company files folder>"
```

It keeps 3 products (200001, 200003, 200004; none of them held out) and only the items, suppliers, price lists and old
BOM sheets they use, in exactly the original layout.

## Build the installer

On **Windows** (PyInstaller does not cross-compile), with Python 3.12 64-bit and
[Inno Setup 6](https://jrsoftware.org/isdl.php) installed:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 1.0.0
```

It runs the tests, bundles everything with PyInstaller (`installer/PriceChangeExplainer.spec`), checks that no `.env`,
key or real data is inside, and builds `dist\PriceChangeExplainer-Setup-1.0.0.exe` with Inno Setup
(`installer/PriceChangeExplainer.iss`).

**Release:** push a tag and `.github/workflows/release.yml` builds the installer on GitHub and attaches it to the
release:

```powershell
git tag v1.0.0
git push origin v1.0.0
```

(If you build by hand instead, attach the `.exe` to the release yourself: Releases → Draft a new release.)

**Test on a clean machine** (Windows 10/11 with no Python, for example Windows Sandbox): install from the Release page,
check the first-run screen, a wrong key rejected by Test key, Use sample data, one answer, closing and reopening
keeps the settings, and uninstalling asks "Also remove my data?".

## Working rules

- Work on a branch and merge through a pull request; commit small. A pull request says what changed and how you checked it.
- Never commit `.env`, a key, installer files (`build/`, `dist/`, `*.exe`) or the company's files (`exports/`, `company_files/`).
- Before pushing, both commands must print nothing:

  ```powershell
  git ls-files | Select-String -Pattern '(^|/)\.env$'
  git grep -n -I -E "sk-[A-Za-z0-9_-]{20,}"
  ```

## Where things live

| To change… | Edit |
| --- | --- |
| The AI prompt | `prompts/explain_v1.txt` (save a new version as `explain_v2.txt` and change `PROMPT_VERSION` in `src/explain.py`) |
| The checks on the AI answer, the fallback, the report layout | `src/explain.py` |
| Reading the SAP exports | `src/clean_sap_exports.py` |
| Reading the Excel price lists (layouts, dates, supplier matching) and old BOM sheets | `src/clean_company_files.py` |
| The comparison, costing dates, remark labels (keyword lists) | `src/compare.py` |
| The page and the first-run screen | `src/app.py` |
| Setting names and defaults (model, prices, timeout) | `src/settings.py` and `.env.example` |
| Port, address, browser start | `src/launcher.py` |
| The installer | `installer/` |
| The sample products | `SAMPLE_PRODUCTS` in `sample_data/make_sample.py` |
| The evaluation questions | `submission/test_set.jsonl` |
