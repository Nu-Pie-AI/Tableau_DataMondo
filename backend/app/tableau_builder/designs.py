"""Ready-made designs (docs/spec.md 5.6): a layout and a theme each, offered next to the
organization's saved designs. Each is our own, adapted from the look of well-made public
Tableau dashboards: their colors, page and cards, and where the number cards and charts sit.
"""

from __future__ import annotations

from typing import Any

from app.tableau_builder.layouts import Box
from app.tableau_builder.spec import Theme


def _boxes(kpis: list[tuple[int, int, int, int]], charts: list[tuple[int, int, int, int]]):
    return [Box(kind="kpi", col=c, row=r, w=w, h=h) for c, r, w, h in kpis] + [
        Box(kind="chart", col=c, row=r, w=w, h=h) for c, r, w, h in charts
    ]


DESIGNS: list[dict[str, Any]] = [
    {
        "id": "soft-cards",
        "name": "Soft cards",
        "description": "Very rounded white cards on light grey, in blues. Four numbers, then "
        "charts in pairs.",
        "boxes": _boxes(
            [(0, 0, 3, 2), (3, 0, 3, 2), (6, 0, 3, 2), (9, 0, 3, 2)],
            [(0, 2, 6, 4), (6, 2, 6, 4), (0, 6, 6, 4), (6, 6, 6, 4), (0, 10, 6, 4), (6, 10, 6, 4)],
        ),
        "theme": Theme(
            palette="custom",
            colors=["#325bb0", "#7692b9", "#1a3d50", "#4e79a7", "#b4b4b4", "#898989"],
            page="#f5f5f5",
            card="#ffffff",
            radius=20,
        ),  # fmt: skip
    },
    {
        "id": "people-metrics",
        "name": "People metrics",
        "description": "Rounded near-white cards in teal and orange. Six numbers across, then a "
        "row of three charts and a wide one beside a narrow one.",
        "boxes": _boxes(
            [(0, 0, 2, 2), (2, 0, 2, 2), (4, 0, 2, 2), (6, 0, 2, 2), (8, 0, 2, 2), (10, 0, 2, 2)],
            [(0, 2, 5, 4), (5, 2, 3, 4), (8, 2, 4, 4), (0, 6, 7, 4), (7, 6, 5, 4)],
        ),
        "theme": Theme(
            palette="custom",
            colors=["#108896", "#ff6a07", "#ffc481", "#283347", "#188c9a", "#c0c0c0"],
            page="#eef1f4",
            card="#fdfdfd",
            radius=10,
        ),  # fmt: skip
    },
    {
        "id": "finance-grid",
        "name": "Finance grid",
        "description": "Square outlined cards in navy and cyan. Four numbers, a row of four "
        "small charts, then tall charts at both ends with two between.",
        "boxes": _boxes(
            [(0, 0, 3, 2), (3, 0, 3, 2), (6, 0, 3, 2), (9, 0, 3, 2)],
            [
                (0, 2, 3, 4),
                (3, 2, 3, 4),
                (6, 2, 3, 4),
                (9, 2, 3, 4),
                (0, 6, 3, 6),
                (3, 6, 6, 3),
                (3, 9, 6, 3),
                (9, 6, 3, 6),
            ],
        ),  # fmt: skip
        "theme": Theme(
            palette="custom",
            colors=["#32548a", "#75b2c2", "#30c2ec", "#da6783", "#939c9e", "#d4d4d4"],
            page="#f7f8fa",
            card="#ffffff",
            radius=0,
            border="#b4b4b4",
        ),  # fmt: skip
    },
]


def views() -> list[dict[str, Any]]:
    """The ready-made designs as the screen lists them, like saved ones but not deletable."""
    return [
        {
            "id": f"builtin:{d['id']}",
            "name": d["name"],
            "description": d["description"],
            "boxes": [b.model_dump() for b in d["boxes"]],
            "theme": d["theme"].model_dump(exclude_none=True),
            "mine": False,
            "can_delete": False,
            "built_in": True,
        }
        for d in DESIGNS
    ]
