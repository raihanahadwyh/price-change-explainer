# compare.py
# Compares last year's product cost (Old Product Bom, FY2025) with this year's
# costed BOM from SAP, and links every changed item to its suppliers' 2026 remarks.
#
# Input : the folder written by clean_sap_exports.py and clean_company_files.py
# Output: three CSV files in the output folder
#   compare_products.csv  one line per product: old cost, new cost, change
#   compare_items.csv     one line per component: how much it moved the product cost
#   compare_reasons.csv   one line per supplier price change in 2026, with the remark
#
# Run:
#   python compare.py data\clean data\compare
#   python compare.py data\clean data\compare --product 200001     (also prints a report)
#
# No AI is used here. All numbers are calculated in this script.

import argparse
import difflib
import csv
import json
import os
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

OLD_COSTING_DATE = "2025-12-31"   # printed on every Old Product Bom sheet (cell G3)
NEW_COSTING_DATE = "2026-12-01"   # costing date in SAP_EXPORT_COSTED_BOM.csv
THIS_YEAR = "2026"

# Words used to guess which way a remark says the price moved.
# Malay words are included because some remarks are in Malay ("gaji min naik").
UP_WORDS = ["up", "increase", "hike", "surge", "higher", "surcharge", "naik", "duty", "tariff", "inflation"]
DOWN_WORDS = ["down", "discount", "reduce", "lower", "promo", "better price", "competitive", "cheaper"]
SAME_WORDS = ["no change", "same as last year", "hold price", "hold", "unchanged"]
# Words that name an actual cause. A remark with none of these ("price up",
# "Annual price review") says the price moved but not why, so it is "vague".
CAUSE_WORDS = ["labour", "labor", "wage", "gaji", "resin", "oil", "petrochemical", "plastic", "steel",
               "nickel", "copper", "cu ", "aluminium", "metal", "raw material", "freight", "shipping",
               "container", "red sea", "alu", "ingot", "currency", "duty", "tariff", "usd", "rmb", "eur", "exchange", "fx",
               "volume", "moq", "promo", "competitive", "discount", "commitment", "material cost"]
BLANK_REMARKS = ["", "-", "- ?", "?", "n/a", "na", "nil"]


def read_csv(folder, name):
    with open(Path(folder) / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(folder, name, rows):
    path = Path(folder) / name
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path} ({len(rows)} rows)")


def load_holdout():
    # Products kept unseen for the evaluation are skipped unless EVAL_MODE=1
    path = Path(__file__).resolve().parents[1] / "config" / "holdout.json"
    if not path.exists() or os.getenv("EVAL_MODE") == "1":
        return set()
    with open(path, encoding="utf-8") as f:
        return set(json.load(f)["holdout_products"])


def short(code):
    # 000000000000200001 -> 200001 (easier to read in reports)
    return code.lstrip("0")


# ---------------------------------------------------------------- exchange rates

def sap_rate_on(rates, currency, day):
    # Latest SAP rate (TCURR) that started on or before the given day
    if currency == "MYR":
        return Decimal(1)
    valid = [r for r in rates if r["from_currency"] == currency and r["valid_from"] <= day]
    if not valid:
        raise ValueError(f"no {currency} rate on {day}")
    latest = max(valid, key=lambda r: r["valid_from"])
    return Decimal(latest["rate"])


# ---------------------------------------------------------------- supplier prices

def sap_prices_on(conditions, material, day):
    # All supplier prices (SAP info records) valid for this material on this day
    result = []
    for c in conditions:
        if c["material"] != material:
            continue
        ends_after = c["valid_to"] == "" or c["valid_to"] >= day
        if c["valid_from"] <= day and ends_after:
            result.append(c)
    return result


def price_effect_and_fx_effect(old_unit, new_unit, new_supplier_prices, old_fx):
    # Split the change in unit cost into two parts:
    #   price effect = what the change would be if exchange rates had not moved
    #   fx effect    = the rest, caused by the new exchange rates
    # SAP's unit cost is a simple average of all suppliers' prices in MYR.
    if not new_supplier_prices:
        return Decimal(0), Decimal(0)
    total = Decimal(0)
    for p in new_supplier_prices:
        rate = Decimal(1) if p["currency"] == "MYR" else old_fx.get(p["currency"])
        if rate is None:
            return new_unit - old_unit, Decimal(0)  # cannot split; treat all as price
        total += Decimal(p["price_per_one"]) * rate
    at_old_rates = total / len(new_supplier_prices)
    price_part = at_old_rates - old_unit
    fx_part = new_unit - at_old_rates
    return price_part, fx_part


# ---------------------------------------------------------------- remarks

def mentions(text, words):
    # True if any of the words appears in the text, allowing small typos
    # ("labuor" -> labour, "resni" -> resin), which are common in these sheets.
    if any(w in text + " " for w in words):
        return True
    single_words = [w.strip() for w in words if " " not in w.strip() and len(w.strip()) >= 4]
    for token in re.findall(r"[a-z]+", text):
        if len(token) >= 4 and difflib.get_close_matches(token, single_words, n=1, cutoff=0.8):
            return True
    return False


def label_remark(remark, price_direction):
    # Put each remark in a simple category so the AI step (and the reader)
    # knows how much to trust it. Returns (label, note).
    text = remark.strip().lower()
    if text in BLANK_REMARKS:
        return "blank", "no reason recorded"

    says_up = any(w in text for w in UP_WORDS)
    says_down = any(w in text for w in DOWN_WORDS)
    says_same = any(w in text for w in SAME_WORDS)

    if says_same and price_direction != "same":
        return "contradicts", f"remark says no change but price went {price_direction}"
    if says_up and not says_down and price_direction == "down":
        return "contradicts", "remark says cost up but price went down"
    if says_down and not says_up and price_direction == "up":
        return "contradicts", "remark says down but price went up"
    if "?" in text:
        return "uncertain", "item manager marked it with '?'"
    has_cause = mentions(text, CAUSE_WORDS)
    if says_same and price_direction == "same":
        return "ok", ""
    if not has_cause:
        return "vague", "remark does not say why"
    return "ok", ""


def direction(old, new):
    if new > old:
        return "up"
    if new < old:
        return "down"
    return "same"


def supplier_steps(entries, material):
    # The price list lines for one material, grouped by supplier and sorted by date,
    # so each line can be compared with the same supplier's previous price.
    by_supplier = defaultdict(list)
    for e in entries:
        if e["material"] == material and e["effective_date"] and e["price_per_one"]:
            key = e["vendor"] or e["supplier_as_written"]
            by_supplier[key].append(e)
    for key in by_supplier:
        by_supplier[key].sort(key=lambda e: e["effective_date"])
    return by_supplier


# ---------------------------------------------------------------- main work

def compare(clean_folder, out_folder, only_product=None):
    new_lines = read_csv(clean_folder, "costed_bom.csv")
    new_totals = read_csv(clean_folder, "costed_bom_totals.csv")
    old_lines = read_csv(clean_folder, "old_bom_lines.csv")
    old_totals = read_csv(clean_folder, "old_bom_totals.csv")
    old_fx_rows = read_csv(clean_folder, "old_bom_fx_rates.csv")
    conditions = read_csv(clean_folder, "price_conditions.csv")
    rates = read_csv(clean_folder, "exchange_rates.csv")
    entries = read_csv(clean_folder, "price_list_entries.csv")
    issues = read_csv(clean_folder, "data_issues.csv")

    # data_issues.csv tells us which price-list rows disagree with SAP
    issue_at = defaultdict(list)
    for i in issues:
        issue_at[(i["source_file"], i["source_row"])].append(i["detail"])

    old_by_key = {(l["product"], l["component"]): l for l in old_lines}
    old_total_of = {t["product"]: Decimal(t["material_cost"]) for t in old_totals}
    new_total_of = {t["product"]: Decimal(t["material_cost"]) for t in new_totals}
    old_fx = defaultdict(dict)
    for r in old_fx_rows:
        old_fx[r["product"]][r["currency"]] = Decimal(r["rate_to_myr"])

    holdout = load_holdout()
    products = sorted({l["product"] for l in new_lines})
    if only_product:
        products = [p for p in products if short(p) == only_product.lstrip("0")]
    products = [p for p in products if p not in holdout]

    product_rows, item_rows, reason_rows = [], [], []

    for product in products:
        lines = [l for l in new_lines if l["product"] == product]
        old_total = old_total_of.get(product)
        new_total = new_total_of[product]
        problems = []
        if old_total is None:
            problems.append("no Old Product Bom file for this product")
            old_total = Decimal(0)
        change = new_total - old_total

        sum_of_contributions = Decimal(0)
        for line in lines:
            component = line["component"]
            qty = Decimal(line["qty"])
            new_unit = Decimal(line["unit_cost"])
            old = old_by_key.get((product, component))

            if old is None:
                problems.append(f"{short(component)} is new in the BOM (not in last year's sheet)")
                old_unit = Decimal(0)
            else:
                old_unit = Decimal(old["unit_cost_myr"])
                if Decimal(old["qty"]) != qty:
                    problems.append(f"{short(component)} quantity changed {old['qty']} -> {qty}")

            # contribution = how many MYR this item adds to (or removes from) the product cost
            contribution = Decimal(line["value"]) - (Decimal(old["ext_cost_myr"]) if old else Decimal(0))
            sum_of_contributions += contribution

            new_prices = sap_prices_on(conditions, component, NEW_COSTING_DATE)
            old_prices = sap_prices_on(conditions, component, OLD_COSTING_DATE)
            price_part, fx_part = price_effect_and_fx_effect(old_unit, new_unit, new_prices, old_fx[product])

            item_rows.append({
                "product": short(product),
                "product_desc": line["product_desc"],
                "item_no": line["item_no"],
                "component": short(component),
                "component_desc": line["component_desc"],
                "qty": qty,
                "old_unit_cost": old_unit,
                "new_unit_cost": new_unit,
                "direction": direction(old_unit, new_unit),
                "contribution_myr": round(contribution, 4),
                "share_of_change_pct": round(contribution / change * 100, 1) if change else "",
                "price_effect_myr": round(price_part * qty, 4),
                "fx_effect_myr": round(fx_part * qty, 4),
                "suppliers_last_year": len(old_prices),
                "suppliers_now": len(new_prices),
                "old_source": f"{old['source_file']} / {old['source_sheet']} / row {old['source_row']}" if old else "",
                "new_source": f"{line['source_file']} / line {line['source_line']}",
            })

            # remarks: only for items whose cost moved
            if new_unit == old_unit:
                continue
            steps = supplier_steps(entries, component)
            for supplier, history in steps.items():
                for i, e in enumerate(history):
                    if not e["effective_date"].startswith(THIS_YEAR):
                        continue
                    before = Decimal(history[i - 1]["price_per_one"]) if i > 0 else None
                    after = Decimal(e["price_per_one"])
                    moved = direction(before, after) if before is not None else "first price"
                    label, note = label_remark(e["reason_raw"], moved)
                    flags = [f for f in e["flags"].split("; ") if f]
                    flags += issue_at.get((e["source_file"], e["source_row"]), [])
                    reason_rows.append({
                        "product": short(product),
                        "component": short(component),
                        "component_desc": line["component_desc"],
                        "vendor": short(e["vendor"]) if e["vendor"] else "",
                        "supplier": e["vendor_name_sap"] or e["supplier_as_written"],
                        "effective_date": e["effective_date"],
                        "currency": e["currency"],
                        "price_before": before if before is not None else "",
                        "price_after": after,
                        "change_pct": round((after - before) / before * 100, 2) if before else "",
                        "price_direction": moved,
                        "remark": e["reason_raw"],
                        "remark_label": label,
                        "remark_note": note,
                        "flags": "; ".join(dict.fromkeys(flags)),
                        "source_file": e["source_file"],
                        "source_sheet": e["source_sheet"],
                        "source_row": e["source_row"],
                    })

        # check: the items must add up to the product's total change
        gap = change - sum_of_contributions
        if abs(gap) > Decimal("0.001"):
            problems.append(f"items add up to {sum_of_contributions}, but total changed by {change}")

        product_rows.append({
            "product": short(product),
            "product_desc": lines[0]["product_desc"],
            "old_material_cost": old_total,
            "new_material_cost": new_total,
            "change_myr": change,
            "change_pct": round(change / old_total * 100, 2) if old_total else "",
            "items_up": sum(1 for r in item_rows if r["product"] == short(product) and r["direction"] == "up"),
            "items_down": sum(1 for r in item_rows if r["product"] == short(product) and r["direction"] == "down"),
            "items_same": sum(1 for r in item_rows if r["product"] == short(product) and r["direction"] == "same"),
            "check": "ok" if not problems else " | ".join(problems),
        })

    Path(out_folder).mkdir(parents=True, exist_ok=True)
    write_csv(out_folder, "compare_products.csv", product_rows)
    write_csv(out_folder, "compare_items.csv", item_rows)
    if reason_rows:
        write_csv(out_folder, "compare_reasons.csv", reason_rows)
    return product_rows, item_rows, reason_rows


def print_report(product_rows, item_rows, reason_rows):
    for p in product_rows:
        print()
        print(f"=== {p['product']} {p['product_desc']} ===")
        print(f"Material cost FY2025 {p['old_material_cost']} MYR -> now {p['new_material_cost']} MYR "
              f"({p['change_myr']:+} MYR, {p['change_pct']:+}%)")
        print(f"Items up: {p['items_up']}, down: {p['items_down']}, unchanged: {p['items_same']}. Check: {p['check']}")
        items = [i for i in item_rows if i["product"] == p["product"] and i["direction"] != "same"]
        items.sort(key=lambda i: -abs(i["contribution_myr"]))
        for i in items:
            print(f"  {i['component_desc']:<28} {i['contribution_myr']:+8.4f} MYR "
                  f"({i['share_of_change_pct']}% of change; price {i['price_effect_myr']:+.4f}, fx {i['fx_effect_myr']:+.4f})")
            for r in reason_rows:
                if r["product"] == p["product"] and r["component"] == i["component"]:
                    remark = r["remark"] or "(blank)"
                    tag = "" if r["remark_label"] == "ok" else f"  [{r['remark_label']}: {r['remark_note']}]"
                    print(f"      {r['effective_date']} {r['supplier'][:30]:<30} {r['price_direction']:<5} "
                          f"\"{remark}\"{tag}   <- {r['source_file']} row {r['source_row']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare FY2025 product cost with the current SAP costing")
    parser.add_argument("clean_folder")
    parser.add_argument("out_folder")
    parser.add_argument("--product", help="only this product, e.g. 200001, and print a report")
    args = parser.parse_args()
    result = compare(args.clean_folder, args.out_folder, args.product)
    if args.product:
        print_report(*result)
