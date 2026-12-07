# explain.py
# Writes a procurement-ready answer to "why did this product's cost change?"
#
# The numbers come from compare.py (calculated in code). The AI is only asked to
# group the supplier remarks into themes and summarise them. Everything the AI
# returns is checked against the data before it is shown:
#   - every quoted remark must exist and match the Excel text exactly
#   - blank or contradicting remarks may not be used as reasons
#   - the AI may not add numbers of its own
# If the AI is switched off, fails, times out or returns nothing usable, the same
# report is built without it (the "fallback"), so procurement always gets an answer.
#
# Run:
#   python src/explain.py data/clean data/compare 200001
#   python src/explain.py data/clean data/compare 200001 --no-ai
#
# Settings (in .env or environment variables, see .env.example):
#   LLM_API_KEY, LLM_MODEL, LLM_PROVIDER (openai or fake), LLM_TIMEOUT_SECONDS,
#   LLM_PRICE_INPUT_PER_1M, LLM_PRICE_OUTPUT_PER_1M

import argparse
import csv
import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import settings

PROMPT_VERSION = "explain_v1"
PROMPT_FILE = settings.app_root() / "prompts" / f"{PROMPT_VERSION}.txt"
LOG_FILE = settings.work_folder() / "logs" / "ai_calls.jsonl"

THEMES = [
    "raw material", "labour", "freight and shipping", "import duty and tariff",
    "exchange rate", "commercial terms", "general increase (no specific cause)",
]
# Used by the fallback (no AI) to put remarks into the same themes.
THEME_WORDS = {
    "raw material": ["resin", "oil", "petrochemical", "plastic", "steel", "nickel", "copper", "cu ",
                     "aluminium", "alu ", "ingot", "metal", "raw material", "material cost"],
    "labour": ["labour", "labuor", "labor", "wage", "gaji"],
    "freight and shipping": ["freight", "shipping", "container", "red sea", "surcharge"],
    "import duty and tariff": ["duty", "dtuy", "tariff"],
    "exchange rate": ["usd", "rmb", "eur ", "exchange", "currency", "fx "],
    "commercial terms": ["discount", "dicsount", "promo", "prmoo", "proom", "competitive", "volume",
                         "commitment", "moq"],
}
USABLE_LABELS = {"ok", "uncertain", "vague"}


# ---------------------------------------------------------------- settings

def load_env():
    settings.load_dotenv()


def setting(name, default=None):
    return settings.get(name, default)


def number_setting(name, default=0.0):
    # "0.15", "$0.15", " 0.15 USD" -> 0.15 ; empty or nonsense -> default
    found = re.search(r"\d+(?:\.\d+)?", str(setting(name, "") or ""))
    return float(found[0]) if found else float(default)


def parse_json_answer(answer):
    # The model should send pure JSON, but some wrap it in ```json fences or add text around it.
    if not answer or not answer.strip():
        raise ValueError("the AI returned an empty answer")
    text = answer.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise ValueError(f"the AI answer is not JSON: {text[:120]!r}")


# ---------------------------------------------------------------- data for one product

def read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def build_facts(clean_folder, compare_folder, product):
    product = product.lstrip("0")
    products = [p for p in read_csv(Path(compare_folder) / "compare_products.csv") if p["product"] == product]
    if not products:
        raise SystemExit(f"product {product} not found in compare_products.csv (is it a held-out product?)")
    items = [i for i in read_csv(Path(compare_folder) / "compare_items.csv") if i["product"] == product]
    reasons = [r for r in read_csv(Path(compare_folder) / "compare_reasons.csv") if r["product"] == product]

    changed = [i for i in items if i["direction"] != "same"]
    changed.sort(key=lambda i: -abs(float(i["contribution_myr"])))

    remarks = []
    for n, r in enumerate(reasons, start=1):
        remarks.append({**r, "id": f"R{n}"})

    # 2027 quotes for the components of this product (the "what's likely next" part)
    components = {i["component"].zfill(18) for i in items}
    quotes = []
    entries = read_csv(Path(clean_folder) / "price_list_entries.csv")
    for e in entries:
        if e["material"] in components and e["effective_date"].startswith("2027"):
            quotes.append(e)
    quotes.sort(key=lambda e: (e["material"], e["supplier_as_written"]))
    quote_list = []
    desc = {i["component"]: i["component_desc"] for i in items}
    for n, q in enumerate(quotes, start=1):
        quote_list.append({
            "id": f"Q{n}",
            "component": q["material"].lstrip("0"),
            "component_desc": desc.get(q["material"].lstrip("0"), ""),
            "supplier": q["vendor_name_sap"] or q["supplier_as_written"],
            "currency": q["currency"],
            "price": q["price"],
            "status": q["status"],
            "flags": q["flags"],
            "remark": q["reason_raw"],
            "source_file": q["source_file"], "source_sheet": q["source_sheet"], "source_row": q["source_row"],
        })
    return {"product": products[0], "items": items, "changed": changed, "remarks": remarks, "quotes": quote_list}


def ai_input(facts):
    # Only the fields the AI needs: no vendor numbers, no file paths, no prices it could misuse.
    p = facts["product"]
    return {
        "product": {"number": p["product"], "name": p["product_desc"],
                    "direction": "up" if float(p["change_myr"]) > 0 else "down",
                    "items_up": p["items_up"], "items_down": p["items_down"]},
        "changed_items": [{"component": i["component"], "name": i["component_desc"],
                           "direction": i["direction"], "contribution_myr": i["contribution_myr"]}
                          for i in facts["changed"]],
        "remarks": [{"id": r["id"], "component": r["component"], "supplier": r["supplier"],
                     "date": r["effective_date"], "price_direction": r["price_direction"],
                     "label": r["remark_label"], "remark_text": r["remark"]}
                    for r in facts["remarks"]],
        "quotes_2027": [{"id": q["id"], "component": q["component"], "supplier": q["supplier"],
                         "status": q["status"], "remark_text": q["remark"]}
                        for q in facts["quotes"] if q["status"] == "quoted"],
    }


# ---------------------------------------------------------------- calling the AI

def call_model(payload):
    """Returns (parsed_json, info). Raises on failure so the caller can fall back."""
    provider = setting("LLM_PROVIDER", "openai")
    system_prompt = PROMPT_FILE.read_text(encoding="utf-8")
    # json.dumps escapes quotes and new lines, and we remove the closing tag, so remark text
    # can never "break out" of the data block.
    data = json.dumps(payload, ensure_ascii=False, indent=1).replace("</data>", "")
    user_message = f"<data>\n{data}\n</data>"

    started = time.time()
    if provider == "fake":
        # Stand-in model for tests: costs nothing and needs no key.
        answer = fake_model(payload)
        usage = {"input_tokens": len(user_message) // 4, "output_tokens": len(answer) // 4}
        model = "fake"
    else:
        from openai import OpenAI
        key = setting("LLM_API_KEY") or setting("OPENAI_API_KEY")
        model = setting("LLM_MODEL")
        if not key or not model:
            raise RuntimeError("LLM_API_KEY and LLM_MODEL must be set (see .env.example)")
        client = OpenAI(api_key=key, timeout=number_setting("LLM_TIMEOUT_SECONDS", 30), max_retries=2)
        response = client.chat.completions.create(
            model=model,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system_prompt},
                      {"role": "user", "content": user_message}],
        )
        answer = response.choices[0].message.content or ""
        usage = {"input_tokens": response.usage.prompt_tokens, "output_tokens": response.usage.completion_tokens}

    seconds = round(time.time() - started, 2)
    price_in = number_setting("LLM_PRICE_INPUT_PER_1M")
    price_out = number_setting("LLM_PRICE_OUTPUT_PER_1M")
    cost = usage["input_tokens"] / 1e6 * price_in + usage["output_tokens"] / 1e6 * price_out
    info = {"model": model, "provider": provider, "seconds": seconds, **usage, "cost_usd": round(cost, 6),
            "system_prompt": system_prompt, "user_message": user_message, "raw_answer": answer}
    try:
        parsed = parse_json_answer(answer)
    except ValueError as exc:
        exc.info = info  # keep tokens and raw answer for the log
        raise
    return parsed, info


def fake_model(payload):
    # Groups remarks with the same keyword rules as the fallback. Used by tests only.
    themes = defaultdict(list)
    item_dir = {i["component"]: i["direction"] for i in payload["changed_items"]}
    for r in payload["remarks"]:
        if r["label"] in USABLE_LABELS and r["price_direction"] == item_dir.get(r["component"]):
            themes[(theme_of(r["remark_text"]), r["price_direction"])].append(r)
    return json.dumps({
        "headline": "Supplier remarks point to the themes listed below.",
        "themes": [{"theme": t, "direction": d, "components": sorted({r["component"] for r in rs}),
                    "explanation": f"Suppliers gave {t} as the reason.",
                    "evidence": [{"id": r["id"], "quote": r["remark_text"]} for r in rs]}
                   for (t, d), rs in themes.items()],
        "outlook_2027": [],
        "suspicious_ids": [],
    })


# ---------------------------------------------------------------- checking the AI answer

def normalise(text):
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def looks_like_instruction(text):
    t = normalise(text)
    return any(p in t for p in ["ignore previous", "ignore all", "ignore the above", "you are now",
                                "system prompt", "disregard", "instruction", "as an ai", "assistant"])


def check_answer(answer, facts):
    """Keep only what can be proven from the data. Returns (clean_answer, problems)."""
    problems = []
    remarks = {r["id"]: r for r in facts["remarks"]}
    quotes = {q["id"]: q for q in facts["quotes"]}
    item_dir = {i["component"]: i["direction"] for i in facts["changed"]}

    def check_evidence(evidence, allowed, need_direction=None):
        good = []
        for ev in evidence or []:
            rid, quote = str(ev.get("id", "")), ev.get("quote", "")
            source = allowed.get(rid)
            if source is None:
                problems.append(f"rejected {rid}: no such remark id")
                continue
            if normalise(quote) != normalise(source["remark"] if "remark" in source else ""):
                problems.append(f"rejected {rid}: quote {quote!r} does not match the source text")
                continue
            label = source.get("remark_label", "ok")
            if label not in USABLE_LABELS:
                problems.append(f"rejected {rid}: remark is '{label}' and cannot be a reason")
                continue
            if looks_like_instruction(source["remark"]):
                problems.append(f"rejected {rid}: remark looks like an instruction, not a reason")
                continue
            if need_direction and rid.startswith("R"):
                if source["price_direction"] != item_dir.get(source["component"]):
                    problems.append(f"rejected {rid}: supplier price went {source['price_direction']}, "
                                    f"item went {item_dir.get(source['component'])}")
                    continue
            good.append(rid)
        return list(dict.fromkeys(good))

    # Numbers the AI may repeat: component numbers, numbers inside item names ("STAINLESS 304"),
    # years of the remarks and quotes, and numbers inside the quoted remarks themselves.
    # Amounts and percentages it calculates itself are not allowed; the application shows those.
    known = set()
    for i in facts["items"]:
        known.update(re.findall(r"\d+", i["component"] + " " + i["component_desc"]))
    for r in facts["remarks"]:
        known.add(r["effective_date"][:4])
    for q in facts["quotes"]:
        known.update(re.findall(r"\d+", q["component"] + " " + q["component_desc"]))
    known.update({"2025", "2026", "2027"})

    def no_new_numbers(text, ids, allowed):
        quoted = " ".join(allowed[i]["remark"] for i in ids)
        for number in re.findall(r"\d+(?:[.,]\d+)?", text or ""):
            if number not in quoted and number not in known:
                problems.append(f"removed explanation containing a number not in the data: {number}")
                return False
        return True

    clean = {"headline": "", "themes": [], "outlook_2027": []}
    headline = str(answer.get("headline", ""))
    if headline and not re.search(r"\d", headline):
        clean["headline"] = headline

    for t in answer.get("themes", []) or []:
        theme = t.get("theme")
        if theme not in THEMES:
            problems.append(f"rejected theme {theme!r}: not an allowed theme name")
            continue
        ids = check_evidence(t.get("evidence"), remarks, need_direction=True)
        if not ids:
            problems.append(f"dropped theme {theme!r}: no evidence survived the checks")
            continue
        explanation = str(t.get("explanation", ""))
        if not no_new_numbers(explanation, ids, remarks):
            explanation = ""
        clean["themes"].append({"theme": theme, "direction": t.get("direction", ""), "explanation": explanation,
                                "evidence": ids})

    for t in answer.get("outlook_2027", []) or []:
        if t.get("theme") not in THEMES:
            continue
        ids = check_evidence(t.get("evidence"), quotes)
        if ids:
            explanation = str(t.get("explanation", ""))
            clean["outlook_2027"].append({"theme": t["theme"], "evidence": ids,
                                          "explanation": explanation if no_new_numbers(explanation, ids, quotes) else ""})

    for rid in answer.get("suspicious_ids", []) or []:
        if rid in remarks or rid in quotes:
            problems.append(f"AI flagged {rid} as suspicious text")
    return clean, problems


# ---------------------------------------------------------------- fallback (no AI)

def theme_of(text):
    t = " " + normalise(text) + " "
    for theme, words in THEME_WORDS.items():
        if any(w in t for w in words):
            return theme
    return "general increase (no specific cause)"


def fallback_answer(facts):
    item_dir = {i["component"]: i["direction"] for i in facts["changed"]}
    groups = defaultdict(list)
    for r in facts["remarks"]:
        if (r["remark_label"] in USABLE_LABELS and r["price_direction"] == item_dir.get(r["component"])
                and not looks_like_instruction(r["remark"])):
            groups[(theme_of(r["remark"]), r["price_direction"])].append(r["id"])
    themes = [{"theme": t, "direction": d, "explanation": "", "evidence": ids} for (t, d), ids in groups.items()]
    themes.sort(key=lambda t: -len(t["evidence"]))
    return {"headline": "", "themes": themes, "outlook_2027": []}


# ---------------------------------------------------------------- report

def unexplained_items(facts, used_ids):
    # Decided in code, not by the AI: a changed item with no usable remark in the right direction.
    remarks_by_item = defaultdict(list)
    for r in facts["remarks"]:
        remarks_by_item[r["component"]].append(r)
    out = []
    for i in facts["changed"]:
        own = remarks_by_item[i["component"]]
        cited = [r for r in own if r["id"] in used_ids]
        if cited:
            continue
        same_way = [r for r in own if r["price_direction"] == i["direction"]]
        if not same_way:
            why = "no supplier price change in this direction was recorded in 2026"
        elif all(r["remark_label"] == "blank" for r in same_way):
            why = "no reason recorded"
        else:
            why = "the remarks recorded do not explain it (" + \
                  ", ".join(sorted({r["remark_label"] for r in same_way})) + ")"
        out.append((i, why))
    return out


def md(text):
    # Supplier text is shown as plain text: escape characters that Markdown would turn into
    # links, images, bold text or HTML. (Streamlit does not render raw HTML in st.markdown.)
    return re.sub(r"([\\`*_{}\[\]()<>#+!|~])", r"\\\1", str(text))


def money(x):
    return f"{float(x):+.4f}"


def write_report(facts, answer, problems, used_ai, info, out_path):
    p = facts["product"]
    remarks = {r["id"]: r for r in facts["remarks"]}
    quotes = {q["id"]: q for q in facts["quotes"]}
    used = {rid for t in answer["themes"] for rid in t["evidence"]}
    lines = []
    w = lines.append

    w(f"# Why did {p['product']} {p['product_desc']} change in cost?")
    w("")
    w(f"Material cost FY2025 **{p['old_material_cost']} MYR** -> now **{p['new_material_cost']} MYR** "
      f"(**{money(p['change_myr'])} MYR, {float(p['change_pct']):+.2f}%**). "
      f"Items up: {p['items_up']}, down: {p['items_down']}, unchanged: {p['items_same']}.")
    w("")
    if used_ai and answer["headline"]:
        w(f"**Summary (AI):** {answer['headline']}")
    elif not used_ai:
        w(f"**Summary:** AI not used ({info.get('fallback_reason', 'switched off')}). "
          "Remarks are grouped by keyword below.")
    w("")

    w("## Items that changed")
    w("")
    w("| Item | Contribution (MYR) | Share of change | Price effect | Exchange-rate effect | Source (old / new) |")
    w("| --- | ---: | ---: | ---: | ---: | --- |")
    for i in facts["changed"]:
        w(f"| {i['component']} {i['component_desc']} | {money(i['contribution_myr'])} | "
          f"{i['share_of_change_pct']}% | {money(i['price_effect_myr'])} | {money(i['fx_effect_myr'])} | "
          f"{i['old_source']}; {i['new_source']} |")
    w("")

    w("## Reasons given by suppliers (2026)")
    w("")
    # specific causes first, "no specific cause" last, then by number of remarks
    ordered = sorted(answer["themes"], key=lambda t: (t["theme"].startswith("general"), -len(t["evidence"])))
    for t in ordered:
        w(f"### {t['theme'].capitalize()} ({t['direction']})")
        if t.get("explanation"):
            w(t["explanation"])
        for rid in t["evidence"]:
            r = remarks[rid]
            caution = "" if r["remark_label"] == "ok" else f" *({r['remark_label']}: {r['remark_note']})*"
            w(f"- {r['component_desc']} - {r['supplier']}, {r['effective_date']}, price {r['price_direction']} "
              f"{r['change_pct']}%: \"{md(r['remark'])}\"{caution}  \n"
              f"  `{r['source_file']} / {r['source_sheet']} / row {r['source_row']}`")
        w("")

    gaps = unexplained_items(facts, used)
    if gaps:
        w("## Changes no reason accounts for")
        w("")
        for i, why in gaps:
            w(f"- {i['component']} {i['component_desc']} ({money(i['contribution_myr'])} MYR): {why}")
        w("")

    warnings = [r for r in facts["remarks"] if r["remark_label"] == "contradicts" or r["flags"]]
    if warnings:
        w("## Data to check before answering the customer")
        w("")
        for r in warnings:
            note = r["remark_note"] if r["remark_label"] == "contradicts" else ""
            text = "; ".join(x for x in [note, r["flags"]] if x)
            w(f"- {r['component_desc']} - {r['supplier']}, {r['effective_date']}: \"{md(r['remark']) or '(blank)'}\" "
              f"- {text}  \n  `{r['source_file']} / row {r['source_row']}`")
        w("")

    w("## What is likely to change next (2027 quotes)")
    w("")
    if not facts["quotes"]:
        w("No 2027 quotes recorded yet.")
    for q in facts["quotes"]:
        status = "" if q["status"] == "quoted" else f" **[{q['status']}]**"
        w(f"- {q['component_desc']} - {q['supplier']}: {q['price'] or '-'} {q['currency']}{status} "
          f"\"{md(q['remark']) or '(blank)'}\"  `{q['source_file']} / row {q['source_row']}`")
    if answer["outlook_2027"]:
        w("")
        for t in answer["outlook_2027"]:
            if t["explanation"]:
                w(f"- *{t['theme']}*: {t['explanation']} ({', '.join(t['evidence'])})")
    w("")

    if problems:
        w("## Checks on the AI answer")
        w("")
        for x in problems:
            w(f"- {x}")
        w("")
    w("---")
    w(f"Generated {datetime.now():%Y-%m-%d %H:%M}. Numbers are calculated in code from SAP exports and the "
      f"Old Product Bom files; the AI only groups and summarises the remarks quoted above "
      f"({'model ' + info.get('model', '') + ', prompt ' + PROMPT_VERSION if used_ai else 'AI not used'}).")

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text("\n".join(lines), encoding="utf-8")
    return "\n".join(lines)


def log_call(product, info, problems, status):
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    record = {"time": datetime.now().isoformat(timespec="seconds"), "product": product,
              "run": os.getenv("RUN_LABEL", "app"),  # "app" for normal use, "eval-..." for evaluation runs
              "prompt_version": PROMPT_VERSION, "status": status, "problems": problems,
              **{k: v for k, v in info.items() if k != "system_prompt"}}
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- main

def explain(clean_folder, compare_folder, product, use_ai=True, out_folder="data/answers"):
    load_env()
    facts = build_facts(clean_folder, compare_folder, product)
    info, problems, used_ai = {}, [], False
    answer = None
    if use_ai and setting("LLM_PROVIDER", "openai") != "off":
        try:
            raw, info = call_model(ai_input(facts))
            answer, problems = check_answer(raw, facts)
            used_ai = bool(answer["themes"])
            if not used_ai:
                info["fallback_reason"] = "no AI theme passed the checks"
            log_call(facts["product"]["product"], info, problems, "ok" if used_ai else "rejected")
        except Exception as exc:  # timeout, bad key, no network, bad JSON...
            message = str(exc).replace(setting("LLM_API_KEY") or "<no key>", "***")[:200]
            info = {**getattr(exc, "info", {}), "fallback_reason": f"AI call failed: {type(exc).__name__}: {message}"}
            log_call(facts["product"]["product"], {**info, "error": message}, [], "failed")
    if not used_ai:
        reason = info.get("fallback_reason", "switched off")
        answer, problems = fallback_answer(facts), problems
        info["fallback_reason"] = reason
    out_path = Path(out_folder) / f"{facts['product']['product']}.md"
    report = write_report(facts, answer, problems, used_ai, info, out_path)
    explain.last = {"facts": facts, "answer": answer, "problems": problems, "used_ai": used_ai, "info": info}
    return report, out_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Explain why a product's cost changed")
    parser.add_argument("clean_folder")
    parser.add_argument("compare_folder")
    parser.add_argument("product", help="e.g. 200001")
    parser.add_argument("--no-ai", action="store_true", help="build the answer without calling the AI")
    parser.add_argument("--out", default="data/answers")
    args = parser.parse_args()
    report, path = explain(args.clean_folder, args.compare_folder, args.product, not args.no_ai, args.out)
    print(report)
    print(f"\nsaved to {path}")
