"""Clean the SAP export files into tidy CSV tables.

Reads the files the legacy system writes to its `exports` folder (read only) and
writes clean, machine-readable CSVs to an output folder. Nothing is edited by hand
and the source files are never changed.

Usage:
    python clean_sap_exports.py <exports_folder> <output_folder>

What it fixes:
  * SAP list reports (SAP_EXPORT_*.csv):
      - report title / plant / run-date lines and the blank line repeated on every page
      - the column header and the "-------" underline repeated on every page
      - subtotal lines starting with "*" and the grand total starting with "**"
      - padded text (descriptions are space-filled to a fixed width)
      - European numbers: "," is the decimal mark and "." the thousands mark ("1.000" = 1000)
      - SAP trailing minus sign ("3,45-" = -3.45)
      - dates as DD.MM.YYYY, and 31.12.9999 meaning "no end date"
  * SE16 table dumps (SE16_*.txt): tab separated with a 3-line preamble
      - TCURR.GDATU is an SAP "inverted date": real date = 99999999 - GDATU
  * Codes keep their leading zeros (they are read as text, never as numbers).

Every output row keeps `source_file` and `source_line` so any figure can be traced
back to the exact line of the original export.

The SAP subtotals are not thrown away blindly: they are used as control totals.
The script checks that each product's line count and material cost, each vendor's
condition count, and the grand totals match what SAP printed, and stops with an
error if they do not.
"""

from __future__ import annotations

import csv
import re
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

MAX_FILE_BYTES = 20 * 1024 * 1024  # refuse anything unexpectedly large
DATA_LINE = re.compile(r"^\d{10,18};")  # data rows start with a vendor or material number
OPEN_END = date(9999, 12, 31)


# ---------------------------------------------------------------- value parsers

def sap_number(text: str) -> Decimal:
    """'1.234,56' -> 1234.56 ; '3,45-' -> -3.45 ; '' -> error."""
    s = text.strip()
    if not s:
        raise ValueError("empty number")
    negative = s.endswith("-")
    if negative:
        s = s[:-1]
    s = s.replace(".", "").replace(",", ".")
    try:
        value = Decimal(s)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {text!r}") from exc
    return -value if negative else value


def sap_number_or_blank(text: str) -> str:
    return "" if not text.strip() else str(sap_number(text))


def sap_date(text: str) -> date:
    """'01.10.2025' -> 2025-10-01."""
    d, m, y = text.strip().split(".")
    return date(int(y), int(m), int(d))


def inverted_date(text: str) -> date:
    """SAP TCURR.GDATU: 99999999 - YYYYMMDD. '79738998' -> 2026-10-01."""
    real = str(99999999 - int(text.strip()))
    return date(int(real[:4]), int(real[4:6]), int(real[6:]))


# ---------------------------------------------------------------- file readers

def read_lines(path: Path) -> list[str]:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{path.name} is larger than {MAX_FILE_BYTES} bytes; refusing to read it")
    # utf-8-sig drops a byte-order mark if one is present; CRLF is handled by splitlines
    return path.read_text(encoding="utf-8-sig", errors="strict").splitlines()


def split_report(path: Path):
    """Split an SAP list report into data rows, subtotal rows and the grand total."""
    data, subtotals, grand = [], [], None
    for no, line in enumerate(read_lines(path), start=1):
        if DATA_LINE.match(line):
            data.append((no, [c.strip() for c in line.split(";")]))
        elif line.startswith("**"):
            grand = [c.strip() for c in line.split(";")]
        elif line.startswith("*"):
            subtotals.append([c.strip() for c in line.split(";")])
        # everything else is page furniture: titles, headers, underlines, blank lines
    return data, subtotals, grand


def read_se16(path: Path):
    """SE16 dump: 'Table:', 'Number of entries selected:', blank, header, rows (tab separated)."""
    lines = read_lines(path)
    expected = int(lines[1].split(":")[1])
    header = lines[3].split("\t")
    rows = []
    for no, line in enumerate(lines[4:], start=5):
        if not line.strip():
            continue
        cells = [c.strip() for c in line.split("\t")]
        if len(cells) != len(header):
            raise ValueError(f"{path.name} line {no}: expected {len(header)} columns, got {len(cells)}")
        rows.append((no, dict(zip(header, cells))))
    if len(rows) != expected:
        raise ValueError(f"{path.name}: header says {expected} entries, found {len(rows)}")
    return rows


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    print(f"  wrote {path.name}: {len(rows)} rows")


def check(ok: bool, message: str) -> None:
    if not ok:
        raise SystemExit(f"CONTROL TOTAL FAILED: {message}")


# ---------------------------------------------------------------- cleaners

def clean_bom(src: Path, out: Path) -> None:
    data, subtotals, grand = split_report(src)
    rows = []
    for no, c in data:
        rows.append({
            "product": c[0], "product_desc": c[1], "item_no": c[2],
            "component": c[3], "component_desc": c[4],
            "qty": str(sap_number(c[5])), "uom": c[6],
            "valid_from": sap_date(c[7]).isoformat(),
            "source_file": src.name, "source_line": no,
        })
    # control totals: "*;;;Components for <product>:;15" and "**;;;Total lines;214"
    counts = defaultdict(int)
    for r in rows:
        counts[r["product"]] += 1
    for s in subtotals:
        product = s[3].replace("Components for", "").strip(" :")
        check(counts[product] == int(s[4]), f"{src.name}: {product} has {counts[product]} lines, SAP says {s[4]}")
    check(len(rows) == int(grand[4]), f"{src.name}: {len(rows)} lines, SAP says {grand[4]}")
    write_csv(out / "bom.csv", list(rows[0].keys()), rows)


def clean_costed_bom(src: Path, out: Path) -> None:
    data, subtotals, grand = split_report(src)
    rows = []
    for no, c in data:
        rows.append({
            "product": c[0], "product_desc": c[1], "item_no": c[2],
            "component": c[3], "component_desc": c[4],
            "qty": str(sap_number(c[5])), "uom": c[6],
            "unit_cost": str(sap_number(c[7])), "value": str(sap_number(c[8])), "currency": c[9],
            "source_file": src.name, "source_line": no,
        })
    # control totals: "*;;;;Material cost <product>:;;;;61,6005;MYR"
    totals = defaultdict(Decimal)
    for r in rows:
        totals[r["product"]] += Decimal(r["value"])
    product_totals = []
    for s in subtotals:
        product = s[4].replace("Material cost", "").strip(" :")
        sap_total = sap_number(s[8])
        check(abs(totals[product] - sap_total) <= Decimal("0.0005"),
              f"{src.name}: {product} sums to {totals[product]}, SAP says {sap_total}")
        product_totals.append({"product": product, "material_cost": str(sap_total), "currency": s[9],
                               "source_file": src.name})
    check(len(rows) == int(grand[5]), f"{src.name}: {len(rows)} lines, SAP says {grand[5]}")
    write_csv(out / "costed_bom.csv", list(rows[0].keys()), rows)
    write_csv(out / "costed_bom_totals.csv", list(product_totals[0].keys()), product_totals)


def clean_price_conditions(src: Path, out: Path) -> None:
    data, subtotals, grand = split_report(src)
    rows = []
    for no, c in data:
        price, per = sap_number(c[4]), sap_number(c[6])
        valid_to = sap_date(c[9])
        rows.append({
            "vendor": c[0], "vendor_name": c[1], "material": c[2], "material_desc": c[3],
            "net_price": str(price), "currency": c[5], "price_unit": str(per), "uom": c[7],
            "price_per_one": str(price / per),
            "valid_from": sap_date(c[8]).isoformat(),
            "valid_to": "" if valid_to == OPEN_END else valid_to.isoformat(),  # blank = still valid
            "change_pct": sap_number_or_blank(c[10]),
            "source_file": src.name, "source_line": no,
        })
    counts = defaultdict(int)
    for r in rows:
        counts[r["vendor"]] += 1
    for s in subtotals:
        vendor = s[3].replace("Vendor", "").strip(" :")
        check(counts[vendor] == int(s[4]), f"{src.name}: vendor {vendor} has {counts[vendor]} rows, SAP says {s[4]}")
    check(len(rows) == int(grand[4]), f"{src.name}: {len(rows)} rows, SAP says {grand[4]}")
    write_csv(out / "price_conditions.csv", list(rows[0].keys()), rows)


def clean_se16(src: Path, out: Path) -> None:
    rows = read_se16(src)
    table = src.stem.replace("SE16_", "")
    if table == "LFA1":
        clean = [{"vendor": r["LIFNR"], "vendor_name": r["NAME1"], "country": r["LAND1"],
                  "city": r["ORT01"], "currency": r["WAERS"],
                  "source_file": src.name, "source_line": no} for no, r in rows]
        write_csv(out / "vendors.csv", list(clean[0].keys()), clean)
    elif table == "MARA":
        clean = [{"material": r["MATNR"], "material_type": r["MTART"], "material_group": r["MATKL"],
                  "description": r["MAKTX"], "uom": r["MEINS"],
                  "created_on": f'{r["ERSDA"][:4]}-{r["ERSDA"][4:6]}-{r["ERSDA"][6:]}',
                  "is_finished_product": r["MTART"] == "FERT",
                  "source_file": src.name, "source_line": no} for no, r in rows]
        write_csv(out / "materials.csv", list(clean[0].keys()), clean)
    elif table == "TCURR":
        clean = []
        for no, r in rows:
            rate = Decimal(r["UKURS"]) * Decimal(r["TFACT"]) / Decimal(r["FFACT"])
            clean.append({"rate_type": r["KURST"], "from_currency": r["FCURR"], "to_currency": r["TCURR"],
                          "valid_from": inverted_date(r["GDATU"]).isoformat(), "rate": str(rate),
                          "source_file": src.name, "source_line": no})
        clean.sort(key=lambda x: (x["from_currency"], x["valid_from"]))
        write_csv(out / "exchange_rates.csv", list(clean[0].keys()), clean)
    else:
        print(f"  skipped {src.name}: no cleaner for table {table}")


def cross_checks(out: Path) -> None:
    """Report (do not drop) anything that does not link up."""
    def load(name):
        with (out / name).open(encoding="utf-8") as f:
            return list(csv.DictReader(f))
    materials = {r["material"] for r in load("materials.csv")}
    vendors = {r["vendor"] for r in load("vendors.csv")}
    bom = load("bom.csv")
    prices = load("price_conditions.csv")
    problems = []
    for r in bom:
        if r["component"] not in materials:
            problems.append(f"BOM line {r['source_line']}: component {r['component']} not in MARA")
    priced = {r["material"] for r in prices}
    for comp in sorted({r["component"] for r in bom} - priced):
        problems.append(f"component {comp} is in a BOM but has no price condition")
    for r in prices:
        if r["vendor"] not in vendors:
            problems.append(f"price line {r['source_line']}: vendor {r['vendor']} not in LFA1")
    print("  cross-checks:", "all links found" if not problems else f"{len(problems)} problem(s)")
    for p in problems:
        print("   -", p)


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    run(Path(sys.argv[1]), Path(sys.argv[2]))


def run(src: Path, out: Path) -> None:
    src, out = Path(src), Path(out)
    if not (src / "SAP_EXPORT_COSTED_BOM.csv").exists():
        raise SystemExit(f"{src} does not contain SAP_EXPORT_COSTED_BOM.csv; is it the SAP exports folder?")
    out.mkdir(parents=True, exist_ok=True)
    jobs = {
        "SAP_EXPORT_BOM.csv": clean_bom,
        "SAP_EXPORT_COSTED_BOM.csv": clean_costed_bom,
        "SAP_EXPORT_PRICE_CONDITIONS.csv": clean_price_conditions,
    }
    for name, job in jobs.items():
        path = src / name
        if path.exists():
            print(f"{name}")
            job(path, out)
        else:
            print(f"{name}: not found, skipped")
    for path in sorted(src.glob("SE16_*.txt")):
        print(path.name)
        clean_se16(path, out)
    cross_checks(out)


if __name__ == "__main__":
    main()
