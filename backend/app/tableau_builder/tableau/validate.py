"""Checks on every built workbook (docs/spec.md section 8): the format Tableau Desktop needs to
open it, the official 2026.1 XSD, then the references the XSD can't see (fields, sheets, zones,
windows).

The XSD describes the 2026.1 format (version 26.1, every format feature on). Tableau refuses our
workbooks in that format, so they are written in the format Tableau writes its own files in
(version 18.1 and a list of features; see twb.py). The XSD still checks element names, order and
nesting: it runs on a copy whose header is mapped back to the 2026.1 format."""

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


OPEN_VERSION = "18.1"
LAYOUT_NEEDS = ("dim-percentage", "measure-percentage")
FEATURES_NEEDED = {"simple-id": "SheetIdentifierTracking", "computed-sort": "SortTagCleanup"}


def format_problems(xml: bytes) -> list[str]:
    """What Tableau Desktop needs to open the workbook, learned by opening ours in 2026.3."""
    root = etree.fromstring(xml)
    problems: list[str] = []
    if root.get("version") != OPEN_VERSION or root.get("original-version") is not None:
        problems.append(f"workbook version must be {OPEN_VERSION}, without original-version")
    manifest = root.find("document-format-change-manifest")
    features = {e.tag for e in manifest} if manifest is not None else set()
    if "ManifestByVersion" in features:
        problems.append("ManifestByVersion turns on features Tableau then requires")
    for tag, feature in FEATURES_NEEDED.items():
        if next(root.iter(tag), None) is not None and feature not in features:
            problems.append(f"<{tag}> needs the {feature} format feature")
    if any(d.get("auto-generated") is not None for d in root.iter("devicelayout")):
        # The 2026.1 XSD has it; the 18.1 format Tableau opens ours in refuses it (D2E8DA72).
        problems.append("devicelayout can't carry auto-generated")
    for ds in root.iterfind("datasources/datasource"):
        if ds.get("version") not in (None, OPEN_VERSION):
            problems.append(f"datasource version must be {OPEN_VERSION}")
        layout = ds.find("layout")
        if layout is not None and any(layout.get(a) is None for a in LAYOUT_NEEDS):
            problems.append("datasource layout needs dim-percentage and measure-percentage")
    return problems


def as_xsd_format(xml: bytes) -> etree._Element:
    """A copy with the header in the 2026.1 format the XSD describes."""
    doc = etree.fromstring(xml)
    doc.set("version", "26.1")
    doc.set("original-version", "26.1")
    manifest = doc.find("document-format-change-manifest")
    if manifest is not None:
        for child in list(manifest):
            manifest.remove(child)
        etree.SubElement(manifest, "ManifestByVersion")
    for ds in doc.iterfind("datasources/datasource"):
        if ds.get("version") is not None:
            ds.set("version", "26.1")
        layout = ds.find("layout")
        if layout is not None:
            for attr in LAYOUT_NEEDS:
                layout.attrib.pop(attr, None)
    # The background map of map sheets: Tableau's schema allows it after the view's datasources
    # (as its own error messages list), the 2026.1 XSD doesn't.
    for sources in doc.iterfind("worksheets/worksheet/table/view/mapsources"):
        sources.getparent().remove(sources)
    return doc


def xsd_problems(xml: bytes) -> list[str]:
    doc = as_xsd_format(xml)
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
        # A sort, encoding or slice names one field: Tableau refuses "(A / B)" there with
        # "Qualified Name Parse Error".
        for e in ws.iter():
            for attr in ("column", "using"):
                value = e.get(attr)
                if value and e.tag != "column-instance" and not REFERENCE.fullmatch(value):
                    problems.append(f"{name}: <{e.tag} {attr}> is not one field: {value}")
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
    return format_problems(xml) or xsd_problems(xml) or reference_problems(xml)
