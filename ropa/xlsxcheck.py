"""Checks a written .xlsx for constructs that make Excel report the file as damaged.

openpyxl and LibreOffice accept these silently; Excel does not. Used by tests, the self-test and CI.
"""
from __future__ import annotations

import re
import sys
import zipfile
import xml.dom.minidom

ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def lint(path):
    problems = []
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        ctypes = z.read("[Content_Types].xml").decode("utf8", "replace")
        for n in names:
            if not n.endswith((".xml", ".rels", ".vml")):
                continue
            raw = z.read(n)
            text = raw.decode("utf8", "replace")
            if n.endswith((".xml", ".rels")):
                try:
                    xml.dom.minidom.parseString(raw)
                except Exception as e:
                    problems.append(f"{n}: not well-formed XML ({e})")
            if ILLEGAL.search(text):
                problems.append(f"{n}: contains control characters that are illegal in XML")
            if n.startswith("xl/worksheets/sheet"):
                for f in re.findall(r"<formula[12]>([^<]*)</formula[12]>", text):
                    if f.startswith("="):
                        problems.append(f"{n}: data-validation formula starts with '=' ({f[:40]})")
                for view in re.findall(r"<sheetView\b(?:[^>]*/>|[^>]*>.*?</sheetView>)", text, re.S):
                    panes = re.findall(r'<selection\b[^>]*?pane="([^"]+)"', view)
                    dup = {p for p in panes if panes.count(p) > 1}
                    if dup:
                        problems.append(f"{n}: duplicate selection for pane(s) {sorted(dup)}")
                    if len(re.findall(r"<selection\b", view)) > 4:
                        problems.append(f"{n}: more than 4 selections in a sheet view")
                    pane = re.search(r"<pane\b([^>]*)/>", view)
                    xs = ys = False
                    if pane:
                        xs = bool(re.search(r'xSplit="[1-9]', pane.group(1)))
                        ys = bool(re.search(r'ySplit="[1-9]', pane.group(1)))
                    allowed = {"topLeft"} | ({"topRight"} if xs else set()) | ({"bottomLeft"} if ys else set()) | ({"bottomRight"} if xs and ys else set())
                    bad = [p for p in panes if p not in allowed]
                    if bad:
                        problems.append(f"{n}: selection refers to pane(s) {bad} that the sheet view does not have")
            if n.startswith("xl/comments") and n.endswith(".xml") and f"/{n}" not in ctypes:
                problems.append(f"{n}: comments part missing from [Content_Types].xml")
    return problems


if __name__ == "__main__":
    bad = 0
    for p in sys.argv[1:]:
        probs = lint(p)
        print(f"{p}: {'OK' if not probs else str(len(probs)) + ' problem(s)'}")
        for x in probs:
            print("  -", x)
        bad += len(probs)
    sys.exit(1 if bad else 0)
