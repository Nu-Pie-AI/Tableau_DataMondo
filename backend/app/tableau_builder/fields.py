"""The fields a dashboard sees (docs/spec.md section 5.5): each data file's columns, plus its
calculated fields, with the dashboard's field settings applied.

Everything that checks or draws a chart (``ops``, ``query``, the workbook) reads these
profiles, so a renamed field, a number turned into a dimension or a calculated field works the
same everywhere. The data files themselves never change.
"""

from __future__ import annotations

import copy
from typing import Any

from app.tableau_builder import formula
from app.tableau_builder.spec import Spec, as_profiles


def parameter_values(spec: Spec) -> dict[str, tuple[str, Any]]:
    """The dashboard's parameters for formulas: name -> (type, current value)."""
    return {p.name: (p.type, p.value) for p in spec.parameters}


NUMERIC = ("integer", "number")


def effective(spec: Spec, profiles: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Profiles by source key, with calculated fields added and settings applied.

    A calculated field's column carries ``formula`` (Tableau's syntax) and ``sql`` (DuckDB's),
    both written from its formula now, never read from storage."""
    out: dict[str, dict[str, Any]] = {}
    params = parameter_values(spec)
    for key, base in as_profiles(profiles).items():
        profile = copy.deepcopy(base)
        cols = {c["name"]: c for c in profile["columns"]}
        for calc in spec.calcs:
            if calc.source != key or calc.name in cols or not calc.column:
                continue
            try:
                compiled = formula.compile_formula(calc.formula, cols, params)
            except formula.FormulaError:
                continue  # its columns are gone; charts that use it say so
            column = {**copy.deepcopy(calc.column), "name": calc.name,
                      "formula": compiled.tableau, "sql": compiled.sql}  # fmt: skip
            profile["columns"].append(column)
        for setting in spec.fields:
            if setting.source != key:
                continue
            col = next((c for c in profile["columns"] if c["name"] == setting.field), None)
            if col is None:
                continue
            if setting.label:
                col["label"] = setting.label
            if setting.role and col["type"] in NUMERIC:
                col["role"] = setting.role
            if setting.hidden:
                col["hidden"] = True
            if setting.agg:
                col["default_agg"] = setting.agg
            if setting.format and col["type"] in NUMERIC:
                col["format"] = setting.format
            if setting.kind == "id" and col["type"] in NUMERIC:
                col.update(role="dimension", code=True)
                col.pop("amount", None)
            elif setting.kind == "amount" and col["type"] in NUMERIC:
                col.update(role=setting.role or "measure", amount=True)
                col.pop("code", None)
        out[key] = profile
    return out


def base_columns(profile: dict[str, Any]) -> list[dict[str, Any]]:
    """The columns stored in the data file (what goes into the Tableau extract)."""
    return [c for c in profile["columns"] if not c.get("formula")]
