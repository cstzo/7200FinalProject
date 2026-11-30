#!/usr/bin/env python3
"""Pre-fill a copy of Solution_Check.xlsm with a solution, ready to click "Check Solution".

    python tools/fill_checker.py <Solution_Check.xlsm> <sequence.txt> <out.xlsm> [order_days.csv]

* Writes the sequence into SolutionCheck!B2:B..., with Route1..RouteN labels in
  column A (as the macro labels depot rows) and clears stale rows in A:X, because
  the macro never clears column B itself.
* With order_days.csv (columns ORDERID, plan_day; e.g. results/m2/final_order_days.csv)
  it also rewrites OrderTable!E (DayOfWeek), which the macro reads for its
  day-of-delivery check, so a flex-day plan is checked against its new days.
Only those two sheets' XML is edited; the VBA project and the button are copied byte for byte.
"""

import csv
import re
import sys
import zipfile

from lxml import etree

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
q = lambda t: f"{{{NS}}}{t}"


def col_idx(ref):
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n


def sheet_path(zin, name):
    wb = etree.fromstring(zin.read("xl/workbook.xml"))
    rid = next(s.get(f"{{{RNS}}}id") for s in wb.iter(q("sheet")) if s.get("name") == name)
    rels = etree.fromstring(zin.read("xl/_rels/workbook.xml.rels"))
    tgt = next(r.get("Target") for r in rels if r.get("Id") == rid)
    return "xl/" + tgt.lstrip("/").replace("xl/", "")


def inline(ref, text, style=None):
    c = etree.Element(q("c"), r=ref, t="inlineStr")
    if style:
        c.set("s", style)
    etree.SubElement(etree.SubElement(c, q("is")), q("t")).text = text
    return c


def fill_solution(root, seq):
    labels, k = {}, 0
    for i, v in enumerate(seq):
        if v == 0 and i != len(seq) - 1:
            k += 1
            labels[i] = f"Route{k}"
    sd = root.find(q("sheetData"))
    rows = {int(r.get("r")): r for r in sd.findall(q("row"))}
    for rn, row in rows.items():
        if rn >= 2:
            for c in list(row.findall(q("c"))):
                if col_idx(c.get("r")) <= 24:
                    row.remove(c)
    for i, v in enumerate(seq):
        rn = i + 2
        row = rows.get(rn)
        if row is None:
            row = etree.Element(q("row"), r=str(rn))
            later = [r for n, r in rows.items() if n > rn]
            if later:
                sd.insert(sd.index(min(later, key=lambda r: int(r.get("r")))), row)
            else:
                sd.append(row)
            rows[rn] = row
        cells = []
        if i in labels:
            cells.append(inline(f"A{rn}", labels[i]))
        b = etree.Element(q("c"), r=f"B{rn}", s="10")
        etree.SubElement(b, q("v")).text = str(v)
        cells.append(b)
        for j, c in enumerate(cells):
            row.insert(j, c)
        row.attrib.pop("spans", None)
    return len(labels)


def fill_days(root, days):
    sd = root.find(q("sheetData"))
    n = 0
    for row in sd.findall(q("row")):
        cells = {re.match(r"[A-Z]+", c.get("r")).group(0): c for c in row.findall(q("c"))}
        a = cells.get("A")
        if a is None or a.find(q("v")) is None:
            continue
        try:
            oid = int(float(a.find(q("v")).text))
        except ValueError:
            continue
        if oid in days and "E" in cells:
            e = cells["E"]
            new = inline(e.get("r"), days[oid], e.get("s"))
            row.replace(e, new)
            n += 1
    return n


def main():
    src, seqfile, dst = sys.argv[1:4]
    days = None
    if len(sys.argv) > 4:
        with open(sys.argv[4], newline="") as f:
            days = {int(r["ORDERID"]): r["plan_day"] for r in csv.DictReader(f)}
    seq = [int(x) for x in open(seqfile).read().split()]
    zin = zipfile.ZipFile(src)
    sol, ot = sheet_path(zin, "SolutionCheck"), sheet_path(zin, "OrderTable")
    new = {}
    root = etree.fromstring(zin.read(sol))
    nroutes = fill_solution(root, seq)
    new[sol] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    if days:
        root = etree.fromstring(zin.read(ot))
        nd = fill_days(root, days)
        new[ot] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            zout.writestr(info, new.get(info.filename, zin.read(info.filename)), compress_type=zipfile.ZIP_DEFLATED)
    msg = f"wrote {dst}: {len(seq)} entries, {nroutes} routes"
    if days:
        msg += f", {nd} order days updated in OrderTable"
    print(msg)


if __name__ == "__main__":
    main()
