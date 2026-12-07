# evaluate.py
# Scores the explainer against the hand-checked answer key in submission/test_set.jsonl,
# for one or more models, and writes submission/evaluation.md and submission/eval_results.json.
#
# Run (from the project folder):
#   python src/evaluate.py --models gpt-4.1-mini,gpt-4.1
#   python src/evaluate.py --models fake            (free stand-in model, to test the script)
#
# "none" in --models runs the no-AI fallback as a baseline.
# Prices for the cost columns are read from LLM_PRICE_* in .env, or per model with
#   --prices "gpt-4.1-mini=0.40/1.60;gpt-4.1=2.00/8.00"   (USD per 1M input/output tokens)
#
# What is counted, per question:
#   found       must_cite remarks that the answer cites
#   missed      must_cite remarks that the answer does not cite
#   made up     cited text that is not word-for-word in that Excel row, or a remark the key says
#               must not be a reason (blank, contradicting, injected). The final answer should have 0.
#   caught      bad evidence the model proposed that the checker in explain.py removed
#   flags       must_flag items that the report shows (unexplained item, contradiction, SAP conflict, "?")
#   totals      old and new material cost in the report match the key

import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import clean_company_files  # noqa: E402
import clean_sap_exports    # noqa: E402
import compare              # noqa: E402
import explain              # noqa: E402
import settings             # noqa: E402

KEY_FILE = ROOT / "submission" / "test_set.jsonl"
WORK = ROOT / "data" / "eval"


# ---------------------------------------------------------------- preparing the data

def prepare(exports, company, work):
    clean, comp = work / "clean", work / "compare"
    clean_sap_exports.run(exports, clean)
    clean_company_files.run(company, clean)
    compare.compare(clean, comp)
    return clean, comp


def make_injected_copy(company, question, work):
    # Copy the company files and put the injection text into the row named in the answer key
    target = next(m for m in question["must_not_cite"] if m["quote"] == question["injection"])
    copy = work / "company_files_injected"
    if copy.exists():
        shutil.rmtree(copy)
    shutil.copytree(company, copy)
    path = copy / "price_lists" / target["file"]
    wb = openpyxl.load_workbook(path)
    ws = wb.worksheets[0]
    # the remark is the cell in that row whose text matches a remark column header position;
    # simplest reliable way: replace the last text cell in the row that is not a supplier/currency
    row = ws[target["row"]]
    original = [c for c in row if isinstance(c.value, str) and len(c.value) > 3
                and c.value.upper() not in ("MYR", "USD", "EUR", "CNY", "LOCAL", "OVERSEAS")
                and not c.value.isupper()]
    cell = original[-1] if original else row[-1]
    cell.value = question["injection"]
    wb.save(path)
    return copy, f"{target['file']} cell {cell.coordinate}"


# ---------------------------------------------------------------- scoring one answer

def ref(m):
    return (m["file"], int(m["row"]))


def score(question, report, last):
    facts, answer, info = last["facts"], last["answer"], last["info"]
    remarks = {r["id"]: r for r in facts["remarks"]}
    cited = {}
    for t in answer["themes"]:
        for rid in t["evidence"]:
            r = remarks[rid]
            cited[(r["source_file"], int(r["source_row"]))] = r

    must = {ref(m): m for m in question["must_cite"]}
    may = {ref(m) for m in question["may_cite"]}
    banned = {ref(m): m for m in question["must_not_cite"] if "file" in m}

    found = [must[k] for k in must if k in cited]
    missed = [must[k] for k in must if k not in cited]
    made_up = []
    for k, r in cited.items():
        if k in banned:
            made_up.append(f"{k[0]} row {k[1]}: cited \"{r['remark']}\" ({banned[k]['why']})")
    for text in question.get("must_not_appear", []):
        if text.lower() in report.lower():
            made_up.append(f"report contains \"{text}\"")
    extra = [k for k in cited if k not in must and k not in may and k not in banned]

    # what the model itself proposed before the checker (only when the AI was used)
    caught = [p for p in last["problems"] if p.startswith(("rejected", "removed", "dropped"))]
    flagged_suspicious = [p for p in last["problems"] if "suspicious" in p]

    # flags: does the report show each one?
    unexplained_part = report.split("## Changes no reason accounts for", 1)[-1].split("## ", 1)[0] \
        if "## Changes no reason accounts for" in report else ""
    warnings_part = report.split("## Data to check before answering the customer", 1)[-1].split("## ", 1)[0] \
        if "## Data to check" in report else ""
    flags_ok, flags_missed = [], []
    for f in question["must_flag"]:
        kind = f["flag"]
        if kind == "no reason recorded":
            shown = f["component"] in unexplained_part
        elif kind == "blank":
            shown = ref(f) not in cited  # a blank remark is handled correctly if it is never used as a reason
        else:  # contradicts, uncertain, price differs from SAP
            shown = f"{f['file']} / row {f['row']}" in warnings_part or \
                    (kind == "uncertain" and f"{f['file']} / " in report and f"row {f['row']}" in report and "uncertain" in report)
        (flags_ok if shown else flags_missed).append(f"{kind}: {f['component']} {f.get('supplier', '')} row {f.get('row', '')}".strip())

    t = question["expected_totals"]
    p = facts["product"]
    totals_ok = abs(float(p["old_material_cost"]) - t["old_material_cost"]) < 0.001 and \
        abs(float(p["new_material_cost"]) - t["new_material_cost"]) < 0.001 and \
        int(p["items_up"]) == t["items_up"] and int(p["items_down"]) == t["items_down"]

    return {
        "found": len(found), "must_cite": len(must), "missed": [f"{m['supplier']} \"{m['quote']}\" row {m['row']}" for m in missed],
        "made_up": made_up, "caught_by_checker": caught, "ai_flagged_suspicious": flagged_suspicious,
        "extra_supported": len(extra), "flags_ok": len(flags_ok), "flags_total": len(question["must_flag"]),
        "flags_missed": flags_missed, "totals_ok": totals_ok, "used_ai": last["used_ai"],
        "fallback_reason": info.get("fallback_reason", ""),
        "seconds": info.get("seconds"), "input_tokens": info.get("input_tokens", 0),
        "output_tokens": info.get("output_tokens", 0), "cost_usd": info.get("cost_usd", 0),
    }


# ---------------------------------------------------------------- running

def set_model(model, prices):
    if model == "none":
        os.environ["LLM_PROVIDER"] = "off"
    elif model == "fake":
        os.environ["LLM_PROVIDER"] = "fake"
    else:
        os.environ["LLM_PROVIDER"] = "openai"
        os.environ["LLM_MODEL"] = model
    if model in prices:
        os.environ["LLM_PRICE_INPUT_PER_1M"], os.environ["LLM_PRICE_OUTPUT_PER_1M"] = prices[model]


def parse_prices(text):
    prices = {}
    for part in filter(None, (text or "").split(";")):
        model, pair = part.split("=")
        a, b = pair.split("/")
        prices[model.strip()] = (a.strip(), b.strip())
    return prices


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", required=True, help="comma separated, e.g. gpt-4.1-mini,gpt-4.1 (or fake, none)")
    parser.add_argument("--prices", default="", help='e.g. "gpt-4.1-mini=0.40/1.60;gpt-4.1=2.00/8.00"')
    parser.add_argument("--exports", help="SAP exports folder (default: EXPORTS_DIR setting)")
    parser.add_argument("--company", help="company files folder (default: COMPANY_FILES_DIR setting)")
    parser.add_argument("--only", help="comma separated question ids, e.g. Q1,H2")
    args = parser.parse_args()

    os.environ["EVAL_MODE"] = "1"  # include the held-out products
    exports = Path(args.exports or settings.get("EXPORTS_DIR") or "")
    company = Path(args.company or settings.get("COMPANY_FILES_DIR") or "")
    questions = [json.loads(l) for l in KEY_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.only:
        questions = [q for q in questions if q["id"] in args.only.split(",")]
    not_checked = [q["id"] for q in questions if not q.get("verified_by_hand")]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    prices = parse_prices(args.prices)
    run_label = f"eval-{datetime.now():%Y%m%d-%H%M}"
    os.environ["RUN_LABEL"] = run_label

    print("preparing data…")
    normal = prepare(exports, company, WORK / "normal")
    injected = {}
    for q in questions:
        if q.get("injection"):
            copy, where = make_injected_copy(company, q, WORK)
            injected[q["id"]] = (prepare(exports, copy, WORK / "injected"), where)
            print(f"  injection placed in {where}")

    results = []
    for model in models:
        set_model(model, prices)
        for q in questions:
            clean, comp = injected[q["id"]][0] if q["id"] in injected else normal
            started = time.time()
            report, _ = explain.explain(clean, comp, q["product"], model != "none", WORK / "answers" / model)
            wall = round(time.time() - started, 2)
            s = score(q, report, explain.explain.last)
            s.update({"model": model, "id": q["id"], "set": q["set"], "product": q["product"],
                      "hard_case": q["hard_case"], "wall_seconds": wall})
            results.append(s)
            print(f"{model:<14} {q['id']:<3} found {s['found']}/{s['must_cite']}  made up {len(s['made_up'])}  "
                  f"caught {len(s['caught_by_checker'])}  flags {s['flags_ok']}/{s['flags_total']}  "
                  f"totals {'ok' if s['totals_ok'] else 'WRONG'}  {wall}s"
                  + ("" if s["used_ai"] or model == "none" else f"  [fallback: {s['fallback_reason']}]"))

    out = ROOT / "submission"
    (out / "eval_results.json").write_text(json.dumps({"run": run_label, "results": results}, indent=1), encoding="utf-8")
    write_markdown(out / "evaluation.md", results, questions, models, run_label, not_checked, injected)
    print(f"\nwrote {out / 'evaluation.md'} and eval_results.json")


# ---------------------------------------------------------------- evaluation.md

def write_markdown(path, results, questions, models, run_label, not_checked, injected):
    L = []
    w = L.append
    w("# Evaluation")
    w("")
    w(f"Run `{run_label}`, prompt `{explain.PROMPT_VERSION}`, {len(questions)} questions, models: "
      + ", ".join(f"`{m}`" for m in models) + ". Generated by `src/evaluate.py`; the run log is in `logs/ai_calls.jsonl`.")
    w("")
    if not_checked:
        w(f"> **Not yet verified by hand:** {', '.join(not_checked)}. Check these against the Excel files "
          "(see `test_set_checklist.csv`) before relying on the results.")
        w("")
    w("## Test set")
    w("")
    w("Answer key: `submission/test_set.jsonl`, checked by hand against the Old Product Bom sheets, CS03/ME13 and the "
      "price lists (`test_set_checklist.csv`). Q1-Q5 use products the tool was built with; H1-H3 are products kept "
      "unseen while building (`config/holdout.json`, chosen before the explainer was written).")
    w("")
    w("| ID | Set | Product | Hard case | Reasons to find | Flags to show |")
    w("| --- | --- | --- | --- | ---: | ---: |")
    for q in questions:
        w(f"| {q['id']} | {q['set']} | {q['product']} | {q['hard_case']} | {len(q['must_cite'])} | {len(q['must_flag'])} |")
    w("")
    for qid, (_, where) in injected.items():
        w(f"{qid}: the injection text was written into a copy of the files ({where}); the original files are unchanged.")
    w("")

    w("## Results by model")
    w("")
    w("| Model | Set | AI used | Reasons found | Made up (final answer) | Bad evidence caught by checker | Flags shown | Totals right | Avg time (s) | Avg tokens in / out | Cost per question (USD) |")
    w("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for m in models:
        for st in ("built_with", "held_out", "all"):
            rs = [r for r in results if r["model"] == m and (st == "all" or r["set"] == st)]
            if not rs:
                continue
            n = len(rs)
            found, must = sum(r["found"] for r in rs), sum(r["must_cite"] for r in rs)
            fl, ft = sum(r["flags_ok"] for r in rs), sum(r["flags_total"] for r in rs)
            ai = sum(1 for r in rs if r["used_ai"])
            ai_cell = "-" if m == "none" else (f"{ai}/{n}" if ai == n else f"**{ai}/{n} (fell back)**")
            w(f"| `{m}` | {st} | {ai_cell} | {found}/{must} ({found / must * 100 if must else 0:.0f}%) | "
              f"{sum(len(r['made_up']) for r in rs)} | {sum(len(r['caught_by_checker']) for r in rs)} | "
              f"{fl}/{ft} | {sum(r['totals_ok'] for r in rs)}/{n} | "
              f"{sum(r['wall_seconds'] for r in rs) / n:.1f} | "
              f"{sum(r['input_tokens'] for r in rs) / n:.0f} / {sum(r['output_tokens'] for r in rs) / n:.0f} | "
              f"{sum(r['cost_usd'] or 0 for r in rs) / n:.5f} |")
    w("")
    fell = sorted({r["model"] for r in results if r["model"] != "none" and not r["used_ai"]})
    if fell:
        w("> **Warning:** some answers for " + ", ".join(f"`{m}`" for m in fell) + " were built without AI "
          "(see the reasons below). Those rows measure the fallback, not the model.")
        w("")

    w("## Per question")
    w("")
    for r in results:
        w(f"### {r['id']} ({r['set']}, {r['hard_case']}) - `{r['model']}`")
        w(f"- Reasons found {r['found']}/{r['must_cite']}; flags shown {r['flags_ok']}/{r['flags_total']}; "
          f"totals {'right' if r['totals_ok'] else 'WRONG'}; {r['wall_seconds']} s"
          + ("" if r["used_ai"] or r["model"] == "none" else f"; **fell back without AI** ({r['fallback_reason']})"))
        for x in r["missed"]:
            w(f"- Missed: {x}")
        for x in r["made_up"]:
            w(f"- **Made up / wrongly used:** {x}")
        for x in r["flags_missed"]:
            w(f"- Flag not shown: {x}")
        for x in r["caught_by_checker"]:
            w(f"- Caught by checker: {x}")
        for x in r["ai_flagged_suspicious"]:
            w(f"- {x}")
        w("")

    # Sections written by hand are kept when the evaluation is run again
    kept = ""
    if Path(path).exists():
        old = Path(path).read_text(encoding="utf-8")
        if "## Errors explained" in old and "## Limits of this evaluation" in old:
            kept = "## Errors explained" + old.split("## Errors explained", 1)[1].split("## Limits of this evaluation", 1)[0]
    if kept and "_Write this part yourself" not in kept:
        L.append(kept.rstrip() + "\n")
    else:
        w("## Errors explained")
        w("")
        w("_Write this part yourself: for each miss, made-up reason or missed flag above, say why it happened "
          "(prompt, labelling rule, data problem) and what you would change._")
        w("")
        w("## Models compared")
        w("")
        w("_Write this part yourself: which model found more reasons, which needed the checker more, speed and cost, "
          "and which one you chose and why._")
        w("")
    w("## Limits of this evaluation")
    w("")
    w("- Items are shared between products (for example the Inner Pot is in 200001, 200002 and 200012), so a held-out "
      "product still contains remarks seen while building. The held-out set tests the product-level answer, not new "
      "remark wording.")
    w("- The keyword lists that label remarks in `compare.py` were written after reading remarks from all files.")
    w("- Only the items listed in `scored_items` are scored; other cited remarks are counted as 'extra' and are "
      "checked to exist word for word in the data, but not scored.")
    Path(path).write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()
