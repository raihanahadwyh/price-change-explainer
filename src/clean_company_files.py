"""Clean the company's own Excel files (price lists and old product BOMs).

Usage:
    python clean_company_files.py <company_files_folder> <clean_folder>

<clean_folder> must already hold the output of clean_sap_exports.py (vendors.csv,
materials.csv, price_conditions.csv): SAP is used as the master list of vendor and
material numbers, and as a cross-check of the prices typed into Excel.

The source workbooks are opened read only, formulas are never evaluated (a cell
that starts with "=" is kept as text and flagged), and nothing is edited by hand.

Outputs
  price_list_entries.csv   one row per supplier price line in any price list
  old_bom_lines.csv        one row per component of each FY2025 product costing sheet
  old_bom_supplier_prices.csv  the supplier prices behind each old BOM line
  old_bom_totals.csv       material / labour / overhead / total per product
  old_bom_fx_rates.csv     the exchange rates frozen in each old BOM
  data_issues.csv          everything odd that was found, with file, sheet and row

Price lists come in four layouts; each is detected from its header row:
  A  Date | Supplier | Cur | Price | Why                          (newest first, no "Per")
  B  Supplier | Local/OS | Effective | Cur | Per | Old Price | New Price | % | Reason | Date rec'd
                                                                  (supplier written once, then blank)
  C  No. | Date | Vendor | Curr | Before | After | Chg | Remarks  (no "Per")
  D  Eff. Date | Supplier Name | Origin | CCY | UOM Qty | Unit Price | chg % | Supplier remarks | Recv
                                                                  ("--- 2024 ---" year separator rows)
"""

from __future__ import annotations

import csv
import re
import sys
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import openpyxl

MAX_FILE_BYTES = 10 * 1024 * 1024
YELLOW = "00FFF2CC"  # legend in every price list: "yellow = no reply yet from supplier"
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

LAYOUTS = {
    # layout: (words that identify the header row, column name -> header text)
    "A": ({"date", "supplier", "cur", "price", "why"},
          {"date": "date", "supplier": "supplier", "currency": "cur", "price": "price", "reason": "why"}),
    "B": ({"supplier", "local/os", "effective", "new price"},
          {"supplier": "supplier", "origin": "local/os", "date": "effective", "currency": "cur",
           "per": "per", "old_price": "old price", "price": "new price", "reason": "reason (supplier)",
           "received": "date rec'd"}),
    "C": ({"no.", "date", "vendor", "after"},
          {"date": "date", "supplier": "vendor", "currency": "curr", "old_price": "before",
           "price": "after", "reason": "remarks"}),
    "D": ({"eff. date", "supplier name", "unit price"},
          {"date": "eff. date", "supplier": "supplier name", "origin": "origin", "currency": "ccy",
           "per": "uom qty", "price": "unit price", "reason": "supplier remarks", "received": "recv"}),
}
BLANK_REASONS = {"", "-", "- ?", "?", "n/a", "na", "nil", "none"}
LEGAL_SUFFIXES = r"\b(SDN BHD|SDN\. BHD\.|CO LTD|CO\. LTD\.|LTD|GMBH|INC|JSC|CORP|PTE)\b"

issues: list[dict] = []


def issue(kind: str, file: str, sheet: str, row, detail: str) -> None:
    issues.append({"issue": kind, "source_file": file, "source_sheet": sheet,
                   "source_row": row, "detail": detail})


# ---------------------------------------------------------------- value parsers

def to_date(value) -> date | None:
    """Excel date, '01/09/2024' (day first, as used in Malaysia) or '01-Sep-24'."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return date(int(m[3]), int(m[2]), int(m[1]))
    m = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})-(\d{2,4})", s)
    if m and m[2].lower() in MONTHS:
        year = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return date(year, MONTHS[m[2].lower()], int(m[1]))
    raise ValueError(f"unrecognised date {value!r}")


def to_decimal(value):
    """Return (number or None, currency written in the cell or None)."""
    if value is None or value == "":
        return None, None
    if isinstance(value, bool):
        raise ValueError("boolean in number cell")
    if isinstance(value, (int, float)):
        return Decimal(str(value)), None
    s = str(value).strip().replace(",", "")
    m = re.fullmatch(r"([A-Z]{3})?\s*(-?\d+(?:\.\d+)?)", s)
    if m:
        return Decimal(m[2]), m[1]
    raise ValueError(f"not a number: {value!r}")


def to_per(value) -> Decimal | None:
    if value is None or value == "":
        return None
    if str(value).strip().lower() in ("pc", "pcs", "ea", "each"):
        return Decimal(1)
    number, _ = to_decimal(value)
    return number


def text(value) -> str:
    return "" if value is None else re.sub(r"\s+", " ", str(value)).strip()


# ---------------------------------------------------------------- supplier matching

def norm_name(name: str) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", name.upper())
    s = re.sub(LEGAL_SUFFIXES.replace(r"\.", ""), " ", s)
    return re.sub(r"\s+", " ", s).strip()


class SupplierMatcher:
    """Map the many spellings in Excel ('Ho Chi', 'Texas Polymer') to one SAP vendor number."""

    def __init__(self, vendors_csv: Path):
        with vendors_csv.open(encoding="utf-8") as f:
            self.vendors = [(r["vendor"], r["vendor_name"], norm_name(r["vendor_name"])) for r in csv.DictReader(f)]

    def match(self, name: str):
        key = norm_name(name)
        if not key:
            return None, "blank"
        exact = [v for v in self.vendors if v[2] == key]
        if exact:
            return exact[0], "exact"
        # a shortened name: every word given matches the start of the SAP name
        prefix = [v for v in self.vendors if v[2].split()[:len(key.split())] == key.split()]
        if len(prefix) == 1:
            return prefix[0], "short name"
        if len(prefix) > 1:
            return None, "ambiguous"
        return None, "unknown"


# ---------------------------------------------------------------- price lists

def find_header(ws):
    for row in ws.iter_rows(min_row=1, max_row=15):
        labels = {text(c.value).lower(): c.column for c in row if c.value is not None}
        for layout, (keys, _) in LAYOUTS.items():
            if keys <= set(labels):
                return layout, row[0].row, labels
    return None, None, None


def material_from(path: Path, ws) -> str | None:
    m = re.match(r"PriceList_(\d{6})_", path.name)
    file_mat = m[1] if m else None
    # the sheet itself also states the part number (row 2 "Material 100005", "Part No: 100002", or the title)
    sheet_mat = None
    for row in ws.iter_rows(min_row=1, max_row=4):
        for c in row:
            found = re.search(r"\b(1\d{5})\b", text(c.value))
            if found:
                sheet_mat = found[1]
                break
        if sheet_mat:
            break
    if file_mat and sheet_mat and file_mat != sheet_mat:
        issue("material mismatch", path.name, ws.title, "", f"file name says {file_mat}, sheet says {sheet_mat}")
    mat = sheet_mat or file_mat
    return mat.zfill(18) if mat else None


def read_price_list(path: Path, matcher: SupplierMatcher, sap_per: dict) -> list[dict]:
    wb = openpyxl.load_workbook(path, data_only=False)  # formulas stay as text, never run
    out = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            issue("hidden sheet", path.name, ws.title, "", "hidden sheet was read as well")
        layout, header_row, labels = find_header(ws)
        if not layout:
            issue("no header", path.name, ws.title, "", "no known price-list header found; sheet skipped")
            continue
        material = material_from(path, ws)
        cols = {k: labels.get(v) for k, v in LAYOUTS[layout][1].items()}
        last_supplier, last_origin = "", ""
        for row in ws.iter_rows(min_row=header_row + 1):
            r = row[0].row

            def cell(name):
                col = cols.get(name)
                return row[col - 1] if col and col <= len(row) else None

            values = [c.value for c in row if c.value is not None]
            if not values:
                continue
            if any(isinstance(v, str) and v.startswith("=") for v in values):
                issue("formula", path.name, ws.title, r, "cell contains a formula; kept as text, not evaluated")
            first = text(values[0])
            if re.fullmatch(r"-+\s*\d{4}\s*-+", first):  # layout D year separator
                continue

            supplier_raw = text(cell("supplier").value) if cell("supplier") else ""
            if layout == "B":  # supplier and origin are written only on the first line of each block
                if supplier_raw:
                    last_supplier = supplier_raw
                    last_origin = text(cell("origin").value)
                supplier_raw = supplier_raw or last_supplier
            origin_raw = text(cell("origin").value) if cell("origin") else ""
            if layout == "B" and not origin_raw:
                origin_raw = last_origin

            flags = []
            try:
                eff = to_date(cell("date").value)
            except ValueError as exc:
                eff = None
                flags.append(str(exc))
            if eff is None:
                flags.append("no effective date")

            price_cell = cell("price").value if cell("price") else None
            try:
                price, price_ccy = to_decimal(price_cell)
            except ValueError:
                price, price_ccy = None, None
                flags.append(f"price not a number: {text(price_cell)!r}")
            currency = text(cell("currency").value).upper() if cell("currency") else ""
            if price_ccy and price_ccy != currency:
                flags.append(f"price written as {price_ccy} but currency column says {currency}")

            vendor, how = matcher.match(supplier_raw)
            if how in ("unknown", "ambiguous", "blank"):
                flags.append(f"supplier {how} in SAP: {supplier_raw!r}")

            # price unit: from the sheet where it exists, otherwise from SAP's info record
            per_source = "sheet"
            try:
                per = to_per(cell("per").value) if cell("per") else None
            except ValueError:
                per = None
                flags.append(f"per not understood: {text(cell('per').value)!r}")
            if per is None:
                per = sap_per.get((vendor[0] if vendor else None, material))
                per_source = "SAP info record" if per is not None else "assumed 1"
                if per is None:
                    per = Decimal(1)

            reason = text(cell("reason").value) if cell("reason") else ""
            fill = cell("price") or row[0]
            awaiting = any(c.fill is not None and c.fill.fill_type and c.fill.fgColor.rgb == YELLOW for c in row)
            if awaiting:
                flags.append("highlighted yellow: no reply yet from supplier")
            if "?" in reason:
                flags.append("reason marked uncertain with '?'")

            origin = origin_raw.lower()
            out.append({
                "material": material,
                "vendor": vendor[0] if vendor else "",
                "vendor_name_sap": vendor[1] if vendor else "",
                "supplier_as_written": supplier_raw,
                "supplier_match": how,
                "origin": "local" if origin.startswith("l") else "overseas" if origin.startswith(("o", "os")) else "",
                "fixed_supplier": "fixed" in origin,
                "effective_date": eff.isoformat() if eff else "",
                "currency": currency,
                "price": "" if price is None else str(price),
                "price_unit": str(per),
                "price_unit_source": per_source,
                "price_per_one": "" if price is None else str(price / per),
                "reason_raw": reason,
                "reason_blank": reason.lower() in BLANK_REASONS,
                "status": "awaiting reply" if awaiting else ("no price" if price is None else "quoted"),
                "received": (lambda v: to_date(v).isoformat() if v else "")(cell("received").value) if cell("received") else "",
                "flags": "; ".join(flags),
                "layout": layout,
                "source_file": path.name, "source_sheet": ws.title, "source_row": r,
            })
            for f in flags:
                issue("price list", path.name, ws.title, r, f)
    wb.close()
    return out


def cross_check_with_sap(entries: list[dict], sap_rows: list[dict]) -> None:
    """Every SAP price condition should have a matching Excel line, and the prices should agree."""
    excel = defaultdict(list)
    for e in entries:
        excel[(e["vendor"], e["material"], e["effective_date"])].append(e)
    sap_keys = set()
    for s in sap_rows:
        key = (s["vendor"], s["material"], s["valid_from"])
        sap_keys.add(key)
        matches = [e for e in excel.get(key, []) if e["price_per_one"]]
        if not matches:
            issue("missing in Excel", "", "", "", f"SAP condition line {s['source_line']} ({s['vendor']} "
                  f"{s['material'][-6:]} from {s['valid_from']}) has no price-list line")
            continue
        for e in matches:
            # SAP prints prices rounded to 2 decimals, Excel keeps 4: compare at SAP's precision
            if not same_price(e, s):
                issue("price differs from SAP", e["source_file"], e["source_sheet"], e["source_row"],
                      f"Excel {e['price']} {e['currency']} per {e['price_unit']} vs SAP {s['net_price']} "
                      f"{s['currency']} per {s['price_unit']} (SAP line {s['source_line']})")
    by_pair = defaultdict(list)
    for s in sap_rows:
        by_pair[(s["vendor"], s["material"])].append(s)
    for key, rows in excel.items():
        if key in sap_keys or not key[0] or not key[2] or key[2] >= "2027-01-01":
            continue  # matched already, unknown supplier, or a 2027 quote (not in SAP yet: expected)
        for e in rows:
            # SAP opens no new condition when the price did not change ("No change", "hold price"):
            # the line is fine if the SAP condition valid on that date has the same price.
            valid = [s for s in by_pair[key[:2]]
                     if s["valid_from"] <= key[2] and (not s["valid_to"] or s["valid_to"] >= key[2])]
            if not valid:
                issue("not in SAP", e["source_file"], e["source_sheet"], e["source_row"],
                      f"no SAP price for {e['vendor']} on {key[2]}")
            elif e["price_per_one"] and not same_price(e, valid[0]):
                issue("price differs from SAP", e["source_file"], e["source_sheet"], e["source_row"],
                      f"Excel {e['price']} {e['currency']} from {key[2]} but SAP has {valid[0]['net_price']} "
                      f"{valid[0]['currency']} on that date (SAP line {valid[0]['source_line']})")


def same_price(e: dict, s: dict) -> bool:
    """SAP prints prices rounded half-up to 2 decimals, Excel keeps 4: compare at SAP's precision."""
    from decimal import ROUND_HALF_UP
    xl = (Decimal(e["price"]) * Decimal(s["price_unit"]) / Decimal(e["price_unit"])).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)
    return xl == Decimal(s["net_price"]) and e["currency"] == s["currency"]


# ---------------------------------------------------------------- old product BOMs

def read_old_bom(path: Path):
    wb = openpyxl.load_workbook(path, data_only=False)
    ws = wb["Costing FY2025"] if "Costing FY2025" in wb.sheetnames else wb.worksheets[0]
    product = text(ws["C2"].value).zfill(18)
    costing_date = to_date(ws["G3"].value)
    lines, suppliers, totals = [], [], {"product": product, "costing_date": costing_date.isoformat(),
                                        "source_file": path.name}
    current = None
    for row in ws.iter_rows(min_row=8):
        r = row[0].row
        v = [c.value for c in row]
        a, part = text(v[0]), v[1]
        if part is not None:  # a component line
            current = {
                "product": product, "item_no": a, "component": text(part).zfill(18),
                "description": text(v[2]), "qty": str(to_decimal(v[3])[0]), "uom": text(v[4]),
                "unit_cost_myr": str(to_decimal(v[11])[0]), "ext_cost_myr": str(to_decimal(v[12])[0]),
                "source_file": path.name, "source_sheet": ws.title, "source_row": r,
            }
            lines.append(current)
        if v[5] is not None and current:  # a supplier price line (first one shares the component row)
            suppliers.append({
                "product": product, "component": current["component"], "supplier_as_written": text(v[5]),
                "origin": text(v[6]).lower(), "currency": text(v[7]),
                "price": str(to_decimal(v[8])[0]), "price_unit": str(to_decimal(v[9])[0]),
                "myr_per_unit": str(to_decimal(v[10])[0]),
                "source_file": path.name, "source_sheet": ws.title, "source_row": r,
            })
        label = a.upper()
        if label.startswith("TOTAL MATERIAL COST"):
            totals["material_cost"] = str(to_decimal(v[12])[0])
        elif label.startswith("ASSEMBLY LABOUR"):
            totals["labour"] = str(to_decimal(v[12])[0])
        elif label.startswith("FACTORY OVERHEAD"):
            totals["overhead"] = str(to_decimal(v[12])[0])
        elif label.startswith("TOTAL PRODUCT COST"):
            totals["total_cost"] = str(to_decimal(v[12])[0])
        elif label.startswith(("SUB-TOTAL", "SUBTOTAL")) or (a and part is None and v[5] is None):
            current = None  # category headings and subtotals end a component block

    # control checks: the sheet must agree with itself
    total = sum(Decimal(l["ext_cost_myr"]) for l in lines)
    if abs(total - Decimal(totals.get("material_cost", "0"))) > Decimal("0.001"):
        issue("old BOM total", path.name, ws.title, "", f"lines add up to {total}, sheet says {totals.get('material_cost')}")
    by_comp = defaultdict(list)
    for s in suppliers:
        by_comp[s["component"]].append(Decimal(s["myr_per_unit"]))
    for l in lines:
        prices = by_comp[l["component"]]
        avg = sum(prices) / len(prices)
        if abs(avg - Decimal(l["unit_cost_myr"])) > Decimal("0.0001"):
            issue("old BOM average", path.name, ws.title, l["source_row"],
                  f"average of supplier prices {avg:.5f} differs from unit cost {l['unit_cost_myr']}")

    fx = []
    if "FX Rates" in wb.sheetnames:
        for row in wb["FX Rates"].iter_rows(min_row=3, values_only=True):
            if row[0]:
                fx.append({"product": product, "currency": text(row[0]), "rate_to_myr": str(to_decimal(row[1])[0]),
                           "valid_from": to_date(row[2]).isoformat(), "source_file": path.name})
    wb.close()
    return lines, suppliers, totals, fx


# ---------------------------------------------------------------- main

def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        print(f"  {path.name}: nothing to write")
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"  wrote {path.name}: {len(rows)} rows")


def safe_workbooks(folder: Path):
    for p in sorted(folder.glob("*")):
        if p.name.startswith("~$") or p.is_dir():
            continue  # Excel lock files
        if p.suffix.lower() != ".xlsx":
            issue("skipped file", p.name, "", "", "not an .xlsx file")
            continue
        if p.stat().st_size > MAX_FILE_BYTES:
            issue("skipped file", p.name, "", "", "file too large")
            continue
        yield p


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    run(Path(sys.argv[1]), Path(sys.argv[2]))


def run(src: Path, clean: Path) -> None:
    src, clean = Path(src), Path(clean)
    issues.clear()  # the app may run this more than once
    for needed in ("vendors.csv", "price_conditions.csv"):
        if not (clean / needed).exists():
            raise SystemExit(f"{clean / needed} not found. Run clean_sap_exports.py into the same folder first.")
    for sub in ("price_lists", "Old Product Bom"):
        if not (src / sub).is_dir():
            raise SystemExit(f"{src} has no '{sub}' folder; is it the company files folder?")
    matcher = SupplierMatcher(clean / "vendors.csv")
    with (clean / "price_conditions.csv").open(encoding="utf-8") as f:
        sap_rows = list(csv.DictReader(f))
    sap_per = {(r["vendor"], r["material"]): Decimal(r["price_unit"]) for r in sap_rows}

    entries = []
    for p in safe_workbooks(src / "price_lists"):
        try:
            entries += read_price_list(p, matcher, sap_per)
        except Exception as exc:  # a broken workbook is reported, not allowed to stop the run
            issue("unreadable file", p.name, "", "", f"{type(exc).__name__}: {exc}")
    cross_check_with_sap(entries, sap_rows)
    write_csv(clean / "price_list_entries.csv", entries)

    lines, sups, totals, fx = [], [], [], []
    for p in safe_workbooks(src / "Old Product Bom"):
        try:
            l, s, t, x = read_old_bom(p)
            lines += l; sups += s; totals.append(t); fx += x
        except Exception as exc:
            issue("unreadable file", p.name, "", "", f"{type(exc).__name__}: {exc}")
    write_csv(clean / "old_bom_lines.csv", lines)
    write_csv(clean / "old_bom_supplier_prices.csv", sups)
    write_csv(clean / "old_bom_totals.csv", totals)
    write_csv(clean / "old_bom_fx_rates.csv", fx)
    write_csv(clean / "data_issues.csv", issues)

    counts = defaultdict(int)
    for i in issues:
        counts[i["issue"] if i["issue"] != "price list" else i["detail"].split(":")[0]] += 1
    print("issues found:")
    for k, n in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {n:4d}  {k}")


if __name__ == "__main__":
    main()
