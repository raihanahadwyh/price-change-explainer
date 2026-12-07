# Architecture

![Architecture and data flow](docs/architecture.png)

## What comes from the legacy system, and what is new

| Comes from the legacy system (read only, never changed) | New (this project) |
| --- | --- |
| `SAP_EXPORT_BOM.csv`, `SAP_EXPORT_COSTED_BOM.csv`, `SAP_EXPORT_PRICE_CONDITIONS.csv` (SAP list reports) | Cleaned CSV tables in the work folder (`data/clean/`) |
| `SE16_MARA.txt`, `SE16_LFA1.txt`, `SE16_TCURR.txt` (SAP table dumps) | Comparison tables (`data/compare/`) |
| `company_files/price_lists/*.xlsx` (49 item price lists, 4 layouts, supplier remarks) | Answers (`data/answers/*.md`), AI call log (`logs/ai_calls.jsonl`) |
| `company_files/Old Product Bom/*.xlsx` (FY2025 costing sheets) | Settings (`settings.json` or `.env`) |

The system **never connects to the SAP database**: the only link to SAP is the export files. Nothing is written back
to SAP or to the company's files.

## From the files to one answer, step by step

| # | Step | File | Input → output |
| --- | --- | --- | --- |
| 1 | Clean the SAP exports: drop page headers and repeated column headers, parse `1.234,56` and `3,45-`, dates, inverted TCURR dates; check every SAP subtotal and grand total | `src/clean_sap_exports.py` | exports → `bom.csv`, `costed_bom.csv`, `costed_bom_totals.csv`, `price_conditions.csv`, `vendors.csv`, `materials.csv`, `exchange_rates.csv` |
| 2 | Clean the Excel files: detect the 4 price-list layouts, fill down supplier names, parse 3 date formats and prices written as text, match supplier spellings to SAP vendors, read yellow "no reply yet" rows; read the old BOM sheets and check their own totals; cross-check every Excel price against SAP | `src/clean_company_files.py` | company files + step 1 → `price_list_entries.csv`, `old_bom_*.csv`, `data_issues.csv` |
| 3 | Compare: old vs new unit cost per item, contribution in MYR, price effect vs exchange-rate effect; check that the items add up to the product's total change; link each changed item to its suppliers' 2026 remarks and label each remark (ok / vague / uncertain / blank / contradicts) | `src/compare.py` | steps 1–2 → `compare_products.csv`, `compare_items.csv`, `compare_reasons.csv` |
| 4 | Explain: build the AI input for one product, call the AI, **check** the answer, or fall back without AI; decide unexplained items and warnings in code; write the answer | `src/explain.py` + `prompts/explain_v1.txt` | step 3 → `data/answers/<product>.md`, `logs/ai_calls.jsonl` |
| 5 | Show it: first-run setup, product picker, chart, table, answer, data checks | `src/app.py` | steps 1–4, run on demand |
| 6 | Start it: pick a free port on 127.0.0.1, start the app, open the browser | `src/launcher.py` | — |

All numbers (costs, contributions, percentages) are calculated in steps 1–3, in code, with exact decimals. The AI never
calculates.

## Where the AI is called, what it gets, and how its answer is checked

- **Called from** `explain.call_model()` only, once per question, with a timeout (60 s) and 2 retries.
- **Sent:** for one product, the changed items (number, name, direction, contribution) and the 2026 remarks of their
  suppliers (id, item, supplier, date, which way that supplier's price moved, label, remark text), plus the 2027 quotes.
  Not sent: file paths, vendor numbers, prices, the key, anything about the user.
- **Asked for:** JSON with themes from a fixed list, each citing remark ids and the exact remark text.
- **Checked in code** (`explain.check_answer()`), before anything is shown:
  - the id must exist and the quote must match the Excel text exactly;
  - blank and contradicting remarks can never be a reason;
  - the supplier's price must have moved the same way as the item;
  - a remark that looks like an instruction is rejected;
  - explanations may not contain numbers that are not in the data;
  - themes left without valid evidence are dropped.
  Everything removed is listed under "Checks on the AI answer" and in the log.
- **Fallback:** if there is no key, the call fails or times out, or nothing survives the checks, the same answer is built
  with keyword grouping (`explain.fallback_answer()`).

## Protection points

| Risk | Protection | Where |
| --- | --- | --- |
| Key leaking | Key only in `.env` (developers, git-ignored) or `%APPDATA%\PriceChangeExplainer\settings.json`; the page shows only the last 4 characters and never sends the key to the browser; the key is removed from error messages before logging | `src/settings.py`, `src/app.py`, `src/explain.py` |
| Supplier text steering the AI | Remarks are sent as JSON strings inside `<data>` tags, the prompt says they are untrusted data, instruction-like remarks are rejected, and every citation is checked against the data | `prompts/explain_v1.txt`, `src/explain.py` |
| Supplier text breaking the page | Remarks are escaped before they are shown as Markdown; Streamlit does not render raw HTML | `src/explain.py` (`md()`) |
| Access from other computers | The server listens on `127.0.0.1` only; the settings screen therefore only works on this computer | `src/launcher.py`, `.streamlit/config.toml` |
| Malformed or huge files | Size limits, only `.xlsx` read, formulas never evaluated, control totals must match or the run stops with a plain message | `src/clean_*.py` |
| Settings | One loader: environment variables first (developers), then `settings.json` (installed). Same names as `.env.example` | `src/settings.py` |

## The two layouts

| | Running from source (developers) | Installed system (users) |
| --- | --- | --- |
| Start | `python src/launcher.py` or `streamlit run src/app.py` | Start menu / desktop shortcut → `PriceChangeExplainer.exe` (the launcher) |
| Python and libraries | Your own Python 3.12 + `requirements.txt` | Bundled by PyInstaller in `<install folder>\_internal` |
| Program files | The repository | `%LOCALAPPDATA%\Programs\PriceChangeExplainer` |
| Settings | `.env` in the repository (git-ignored) | `%APPDATA%\PriceChangeExplainer\settings.json` |
| Work data, answers, AI log | `data/` and `logs/` in the repository | `%APPDATA%\PriceChangeExplainer\data` and `\logs` |
| Legacy files | Any folder (`EXPORTS_DIR`, `COMPANY_FILES_DIR`) or `sample_data/` | Folders chosen in the first-run screen, or the built-in sample |
| Address | `http://127.0.0.1:8501` (next free port if busy) | Same |
| Held-out products | Hidden while building (`config/holdout.json`), shown with `EVAL_MODE=1` | Not applicable: all products are shown |
