# make_sample.py - cuts the full legacy files down to a small sample (SUBMISSION.md 3.6)
#
# Keeps 3 finished products and only the items, suppliers, price lists and old product BOM sheets they use.
# The files keep exactly the same layout as the real ones (page headers, subtotals, Excel sheets untouched),
# so the normal code reads them unchanged. Nothing is edited by hand.
#
# Run from the project folder:
#   python sample_data/make_sample.py "<SAP exports folder>" "<company files folder>"
# Writes sample_data/exports/ and sample_data/company_files/.

import json
import re
import shutil
import sys
from pathlib import Path

# Not the held-out products in config/holdout.json (200002, 200006, 200009)
SAMPLE_PRODUCTS = ["000000000000200001", "000000000000200003", "000000000000200004"]
HERE = Path(__file__).resolve().parent


def read_lines(path):
    # keep the original line endings (the exports use CRLF)
    return path.read_bytes().decode("utf-8").splitlines(keepends=True)


def cells(line):
    return [c.strip() for c in line.rstrip("\r\n").split(";")]


def set_cell(line, index, value):
    ending = line[len(line.rstrip("\r\n")):]
    parts = line.rstrip("\r\n").split(";")
    parts[index] = str(value)
    return ";".join(parts) + ending


def cut_report(lines, keep_row, group_of_subtotal, group_of_row, count_index=None):
    """Keep wanted data rows; keep subtotals of groups that still have rows (with a new count);
    recompute the grand total count. Page headers stay as they are."""
    kept, counts, out = 0, {}, []
    for line in lines:
        c = cells(line)
        if re.match(r"^\d{10,18}$", c[0]):
            if keep_row(c):
                out.append(line)
                kept += 1
                g = group_of_row(c)
                counts[g] = counts.get(g, 0) + 1
        elif c[0] == "**":
            idx = max(i for i, x in enumerate(c) if re.fullmatch(r"\d+", x))
            out.append(set_cell(line, idx, kept))
        elif c[0] == "*":
            g = group_of_subtotal(c)
            if counts.get(g):
                out.append(set_cell(line, count_index, counts[g]) if count_index is not None else line)
        else:
            out.append(line)
    return out


def write(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("".join(lines).encode("utf-8"))


def cut_se16(src, dst, keep):
    lines = read_lines(src)
    header, rows = lines[:4], [l for l in lines[4:] if l.strip() and keep(l.split("\t")[0].strip())]
    header[1] = re.sub(r"\d+", str(len(rows)), header[1], count=1)
    write(dst, header + rows)
    return len(rows)


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__ or "usage: make_sample.py <exports> <company_files>")
    exports, company = Path(sys.argv[1]), Path(sys.argv[2])
    holdout = json.loads((HERE.parent / "config" / "holdout.json").read_text())["holdout_products"] \
        if (HERE.parent / "config" / "holdout.json").exists() else []
    assert not set(SAMPLE_PRODUCTS) & set(holdout), "a sample product is a held-out product"

    out_exp, out_cf = HERE / "exports", HERE / "company_files"
    for folder in (out_exp, out_cf):
        if folder.exists():
            shutil.rmtree(folder)

    # 1. BOM: the 3 products and their components
    bom = read_lines(exports / "SAP_EXPORT_BOM.csv")
    components = {cells(l)[3] for l in bom if cells(l)[0] in SAMPLE_PRODUCTS}
    product_of_sub = lambda c: c[3].replace("Components for", "").strip(" :")
    write(out_exp / "SAP_EXPORT_BOM.csv",
          cut_report(bom, lambda c: c[0] in SAMPLE_PRODUCTS, product_of_sub, lambda c: c[0], count_index=4))

    # 2. Costed BOM: same products (their material cost subtotals stay exactly as SAP printed them)
    costed = read_lines(exports / "SAP_EXPORT_COSTED_BOM.csv")
    write(out_exp / "SAP_EXPORT_COSTED_BOM.csv",
          cut_report(costed, lambda c: c[0] in SAMPLE_PRODUCTS,
                     lambda c: c[4].replace("Material cost", "").strip(" :"), lambda c: c[0]))

    # 3. Price conditions: only the components above; vendor subtotals recounted
    pc = read_lines(exports / "SAP_EXPORT_PRICE_CONDITIONS.csv")
    vendors = {cells(l)[0] for l in pc if re.match(r"^\d{10}$", cells(l)[0]) and cells(l)[2] in components}
    write(out_exp / "SAP_EXPORT_PRICE_CONDITIONS.csv",
          cut_report(pc, lambda c: c[2] in components, lambda c: c[3].replace("Vendor", "").strip(" :"),
                     lambda c: c[0], count_index=4))

    # 4. SE16 tables
    n_mara = cut_se16(exports / "SE16_MARA.txt", out_exp / "SE16_MARA.txt",
                      lambda m: m in components or m in SAMPLE_PRODUCTS)
    n_lfa1 = cut_se16(exports / "SE16_LFA1.txt", out_exp / "SE16_LFA1.txt", lambda v: v in vendors)
    shutil.copyfile(exports / "SE16_TCURR.txt", out_exp / "SE16_TCURR.txt")

    # 5. Company Excel files: copied unchanged, only the ones the sample needs
    (out_cf / "price_lists").mkdir(parents=True)
    (out_cf / "Old Product Bom").mkdir(parents=True)
    wanted = {m[-6:] for m in components}
    lists = [p for p in (company / "price_lists").glob("PriceList_*.xlsx") if p.name.split("_")[1] in wanted]
    for p in lists:
        shutil.copyfile(p, out_cf / "price_lists" / p.name)
    boms = [p for p in (company / "Old Product Bom").glob("OldBOM_*.xlsx")
            if any(f"_{prod[-6:]}_" in p.name for prod in SAMPLE_PRODUCTS)]
    for p in boms:
        shutil.copyfile(p, out_cf / "Old Product Bom" / p.name)

    print(f"sample: {len(SAMPLE_PRODUCTS)} products, {len(components)} items, {len(vendors)} suppliers")
    print(f"  SE16_MARA {n_mara} rows, SE16_LFA1 {n_lfa1} rows, {len(lists)} price lists, {len(boms)} old BOM sheets")


if __name__ == "__main__":
    main()
