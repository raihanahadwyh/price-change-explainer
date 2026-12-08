# Price Change Explainer

**Why did this product's cost go up?** Price Change Explainer answers that question for the procurement team of
Randicor Epic Sdn Bhd in about half a minute. It compares this year's SAP costing of a product with last year's
costing sheet, shows which items went up or down and by how much, and lists the reason each supplier gave, quoted
word for word with the Excel file and row it came from. An AI groups the reasons into themes and writes a short
summary; every reason it uses is checked against the data before it is shown.

By **RAIHANAH ADAWIYAH BINTI SHAHARUDDIN** · Capstone 1, Scenario 1 · Licence: [MIT](LICENSE)

> ## Which scenario fits you?
> This is **Scenario 1**: the company does not change how it works. Suppliers keep emailing prices and the item
> manager keeps the Excel price lists, and this tool finds the reasons behind a price change.
> If your company is **ready to adopt a new supplier price submission system**, go to
> [Price change explainer extended](https://github.com/raihanahadwyh/price-change-explainer-extended) (Scenario 2).

## Demo video

<!-- Drag your .mp4 (3 minutes or less, under 10 MB) into this README on GitHub; the link it creates goes here. -->
<video controls src="https://github.com/raihanahadwyh/price-change-explainer/releases/download/v1.0.0/demo.mp4" title="VIDEO LINK HERE"></video>

## Who uses it and what it does

**Procurement staff** who get a question from sales or a distributor such as *"Why is the Rice Cooker 1.8L 6% dearer?"*

1. Pick the product.
2. See last year's and this year's material cost, and a chart of the items that moved it most.
3. Press **Explain**: the supplier reasons, grouped into themes (raw material, labour, freight, duty, exchange rate,
   commercial terms), each with its source file and row.
4. See what the tool could **not** explain (for example "no reason recorded"), and what to check before answering
   (a remark that contradicts the price, a price in Excel that differs from SAP, an uncertain "?" remark).
5. See the 2027 quotes already received: what is likely to change next.

It reads only the files the legacy SAP system exports and the company's own Excel files. **It never connects to the
SAP database and never changes any file.**

## Install and use (no programming needed)

1. **Download** `PriceChangeExplainer-Setup-1.0.0.exe` from the
   [Releases page](https://github.com/raihanahadwyh/price-change-explainer/releases/latest).
2. **Run it.** Windows may say *"Windows protected your PC"* because the installer is not code-signed: click
   **More info**, then **Run anyway**. Click Next until Finish. No administrator rights are needed.
3. **Open** *Price Change Explainer* from the Start menu or the desktop icon. A small black window opens (it shows the
   address; **closing it stops the system**) and your browser opens the app.
4. **First time only:**
   - paste your **OpenAI API key** ([get one here](https://platform.openai.com/api-keys)) and press **Test key**;
   - press **Use sample data**, or select the folder with the SAP export files and the folder with the company's
     Excel files (the screen tells you what it found in each);
   - press **Save and start**.

   ![First-run screen](docs/first_run.png)
5. **Use it:** choose a product and press **Explain**.

**Try it with the sample:** the sample has 3 products: Rice Cooker 1.8L (200001), Electric Kettle 1.7L (200003) and
Air Fryer 4L (200004). Start with **Rice Cooker 1.8L**: it shows a reason that contradicts the price, an item whose
suppliers gave no reason at all (the copper heating coil), and a price that differs between Excel and SAP.

### Your key, your cost

The key is your own and the AI service charges **your** account. One question costs about **USD 0.003** with the
default model (gpt-6-luna, about 9,300 tokens in and 4,400 out); see
[submission/cost_estimate.md](submission/cost_estimate.md). Without a key, or if the AI fails, you still get the full
comparison and all quoted reasons, grouped by keyword instead of by the AI.

### Where your data lives

| What | Where |
| --- | --- |
| Settings and your key | `%APPDATA%\PriceChangeExplainer\settings.json` (only on this computer; the page only ever shows the last 4 characters of the key) |
| Cleaned data, answers, AI call log | `%APPDATA%\PriceChangeExplainer\data` and `\logs` |
| Your SAP exports and Excel files | Wherever you keep them. Read only; never changed |
| The program and the sample data | The install folder (sample data is read only) |

**Uninstall:** Windows Settings → Apps → *Price Change Explainer* → Uninstall. It asks *"Also remove my data?"*
(default **No**, so a reinstall keeps your settings).

### Troubleshooting

| Problem | What to do |
| --- | --- |
| The page does not open | Look at the black window: it shows the address, for example `http://127.0.0.1:8501`. Type it into your browser. If the window closed, start the program again |
| Key rejected | The settings screen opens by itself. Check the key at platform.openai.com (copied completely? credit left? model allowed for your project?), paste it again and press **Test key** |
| Port in use | Nothing to do: the program takes the next free port (8502, 8503, …) and shows it in the black window |
| Folder not accepted | The screen says what it found. The SAP folder must contain `SAP_EXPORT_COSTED_BOM.csv` and `SAP_EXPORT_PRICE_CONDITIONS.csv`; the company folder must contain the `price_lists` and `Old Product Bom` folders |
| An answer says "AI not used" | The reason is shown above the answer (no key, time-out, service down). The comparison and quoted reasons are still complete |

## Time saved

For one question about one product of about 16–19 items, of which about 16 changed price, with 3–4 suppliers per
item. "Before" is the manual process described in the brief; "after" was measured on the prototype with a stopwatch.

| Step | Before (minutes) | After (minutes) |
| --- | ---: | ---: |
| Open the product's current costing in SAP (CS03) and download the BOM | 5 | 0 (read from the exports) |
| Open last year's Old Product Bom sheet and line the items up with the new BOM | 10 | 0 |
| Compare unit costs, find the items that changed, work out how much each adds | 15 | 0 |
| For each changed item, open its price list and find each supplier's 2026 remark (~16 items × 3 min) | 45 | 0 |
| Spot blank, uncertain or contradicting remarks and prices that differ from SAP | 15 | 0 (flagged by the tool) |
| Open the tool, choose the product, press Explain and wait for the answer | 0 | 1 |
| Read the answer and check the flagged items | 0 | 5 |
| Write the reply to sales / the distributor | 15 | 5 |
| **Total** | **105** | **11** |

**Time saved: about 94 minutes per question (about 90%).** Assumptions: the person knows SAP and the Excel files;
"before" times are estimates of the manual steps; the "after" times are YOUR STOPWATCH MEASUREMENTS (replace if yours
differ); the AI answer itself takes about 25 seconds (average of the evaluation run).

## Results in short

- 8 test questions (3 on products kept unseen while building), two models compared:
  gpt-6-luna found 109 of 109 expected reasons, gpt-4.1-mini 101 of 109; **no made-up reason reached an answer**
  with either model, because the checker removed every invalid citation (15 for gpt-4.1-mini, 5 for gpt-6-luna).
- Both models refused a prompt-injection test hidden in a supplier remark.
- Details: [submission/evaluation.md](submission/evaluation.md) · Cost: [submission/cost_estimate.md](submission/cost_estimate.md)

## Assumptions

- This year's cost is the SAP costed BOM; last year's is the FY2025 Old Product Bom sheet. Both have the same items and
  quantities, so the whole change comes from prices (the tool checks this and reports any item added, removed or
  with a changed quantity).
- SAP's unit cost is the plain average of all suppliers' prices valid on the costing date, converted at the latest
  rate (verified: reproduces the costed BOM within rounding). The SAP export rounds prices to 2 decimals; the Excel
  price lists keep 4.
- A "reason" is the remark typed in the Excel price list for that supplier's price change in 2026.
- Supplier names in Excel are matched to SAP vendors by name; names SAP does not know are flagged, not dropped.

## Risks and where the AI answer should not be trusted

- **The tool can only find reasons someone wrote down.** A blank or vague remark ("price up") is reported as such;
  the true cause may be different.
- **Remarks are not verified facts.** "Aluminium price increase" is what the supplier said, not proof.
- **Theme grouping is the AI's judgement.** It may put a remark under a neighbouring theme; the quoted text and
  source row are always shown so a person can check.
- **The labels "vague" and "contradicts" come from keyword rules** in `src/compare.py`; unusual wording can be
  labelled wrongly.
- **Do not forward the answer as it is.** It contains internal warnings and 2027 quotes; procurement writes the reply.
- Data typed into Excel can disagree with SAP (two such typos exist in the data); the tool flags these but cannot say
  which value is right.

## Improvement plan

**The prototype.** The AI summary lists every theme instead of leading with the items that moved the cost most; next I
would give it the top three items and ask for a ranked 3–4 sentence customer reply, kept separate from the internal
warnings. The keyword labels should be replaced by a small reviewed list of cause codes. It is a single-user desktop
tool: a shared version for the procurement team would need sign-in. Effort: about one to two weeks.

**The company's way of working.** The tool is limited by what item managers type. The root fix is to capture the
reason when the price arrives:
1. **Standard price list template (first, about 2 weeks, low cost):** one layout for all 49 price lists, with a
   required *reason category* drop-down (raw material, labour, freight, duty, exchange rate, commercial, other) plus
   free text, and a *confirmed with supplier* yes/no instead of "?". Item managers have to change their habit; the
   risk is that they choose "other" every time, so procurement reviews blanks and "other" each month.
2. **Ask suppliers for the reason in the quotation:** a short quotation form that suppliers fill in with their new
   price and cause. Suppliers who keep sending free-form emails are entered by the item manager as before.
3. **Keep the reason with the price in SAP:** enter the reason category in the info record text when the item
   manager updates SAP (ME12), so the reason and the price live in one place. Needs the SAP key user and some
   training; risk: extra minutes per price change.

Order: template first (cheap, no IT), then the supplier form, then SAP; this is also the path towards Scenario 2.

## Project layout

| Folder | What is in it |
| --- | --- |
| `src/` | The code: cleaners, comparison, AI explainer with checker, app, launcher |
| `prompts/` | The versioned AI prompt |
| `sample_data/` | 3-product sample cut from the legacy files by `sample_data/make_sample.py` |
| `submission/` | Test set, evaluation, cost estimate |
| `logs/` | Run log of AI calls (no keys) |
| `installer/` | Scripts that build the Windows installer |
| `tests/` | Automated tests (no AI cost) |

Developers: see [DEVELOPING.md](DEVELOPING.md). How it fits together: [ARCHITECTURE.md](ARCHITECTURE.md).

## AI assistance

I used an AI assistant (Claude) to help write the cleaning, comparison, explainer, evaluation and installer code and to
draft the documentation, including first drafts of the evaluation write-up, the time-saved table and the improvement
plan. I checked the answer key against the source files by hand, ran the tests and the evaluation myself, measured the
"after" times, and reviewed and edited every document. <!-- Edit this paragraph so it says exactly what you did. -->
