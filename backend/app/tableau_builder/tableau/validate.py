"""Checks on every built workbook (docs/spec.md section 8): the official 2026.1 XSD, then the
references the XSD can't see (fields, sheets, zones, windows)."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from lxml import etree

XSD_DIR = Path(__file__).resolve().parent / "xsd"
XSD = XSD_DIR / "twb_2026.1.0.xsd"
XS = "{http://www.w3.org/2001/XMLSchema}"
# [datasource].[instance], where names may contain "]]".
REFERENCE = re.compile(r"\[((?:[^\]]|\]\])+)\]\.\[((?:[^\]]|\]\])+)\]")
GENERATED = {"[Latitude (generated)]", "[Longitude (generated)]"}


@cache
def schema() -> etree.XMLSchema:
    """The TWB schema, with local stand-ins for the namespaces it imports without a location."""
    tree = etree.parse(str(XSD))
    for imp in tree.getroot().iter(f"{XS}import"):
        stub = "user.xsd" if "tableausoftware" in (imp.get("namespace") or "") else "xml.xsd"
        imp.set("schemaLocation", (XSD_DIR / stub).as_uri())
    return etree.XMLSchema(tree)


def xsd_problems(xml: bytes) -> list[str]:
    doc = etree.fromstring(xml)
    checker = schema()
    if checker.validate(doc):
        return []
    return [f"line {e.line}: {e.message}" for e in list(checker.error_log)[:10]]


def _refs(text: str | None) -> list[tuple[str, str]]:
    return [(f"[{d}]", f"[{n}]") for d, n in REFERENCE.findall(text or "")]


def reference_problems(xml: bytes) -> list[str]:
    root = etree.fromstring(xml)
    problems: list[str] = []
    sources = {d.get("name"): d for d in root.iterfind("datasources/datasource")}
    columns = {name: {c.get("name") for c in ds.iterfind("column")} for name, ds in sources.items()}
    sheets = [w.get("name") for w in root.iterfind("worksheets/worksheet")]
    if len(set(sheets)) != len(sheets):
        problems.append("worksheet names are not unique")
    for ws in root.iterfind("worksheets/worksheet"):
        name = ws.get("name")
        view = ws.find("table/view")
        deps = view.find("datasource-dependencies") if view is not None else None
        if deps is None:
            problems.append(f"{name}: no datasource-dependencies")
            continue
        ds = deps.get("datasource")
        if ds not in sources:
            problems.append(f"{name}: unknown datasource {ds}")
            continue
        dep_cols = {c.get("name") for c in deps.iterfind("column")}
        for col in dep_cols - GENERATED:
            if col not in columns[ds]:
                problems.append(f"{name}: column {col} is not in the datasource")
        instances = {i.get("name") for i in deps.iterfind("column-instance")}
        for inst in deps.iterfind("column-instance"):
            if inst.get("column") not in dep_cols:
                problems.append(f"{name}: {inst.get('name')} uses an unlisted column")
        texts = [ws.findtext("table/rows"), ws.findtext("table/cols")]
        texts += [
            e.get("column") for e in ws.iter() if e.get("column") and e.tag != "column-instance"
        ]
        texts += [e.get("using") for e in ws.iter() if e.get("using")]
        texts += [c.text for c in ws.iterfind("table/view/slices/column")]
        for text in texts:
            for d, inst in _refs(text):
                if d != f"[{ds}]":
                    problems.append(f"{name}: reference to another datasource {d}")
                elif inst not in instances and inst not in GENERATED:
                    problems.append(f"{name}: {inst} is not a column instance of the sheet")
        for level in (e.get("level") for e in ws.iter() if e.get("level")):
            if level not in instances:
                problems.append(f"{name}: filter level {level} is not a column instance")
    for dash in root.iterfind("dashboards/dashboard"):
        for zone in dash.iter("zone"):
            if zone.get("name") is not None and zone.get("name") not in sheets:
                problems.append(f"{dash.get('name')}: zone shows unknown sheet {zone.get('name')}")
    dashboards = {d.get("name") for d in root.iterfind("dashboards/dashboard")}
    for window in root.iterfind("windows/window"):
        known = dashboards if window.get("class") == "dashboard" else set(sheets)
        if window.get("name") not in known:
            problems.append(f"window {window.get('name')} has no sheet or dashboard")
    return problems


def problems(xml: bytes) -> list[str]:
    return xsd_problems(xml) or reference_problems(xml)
