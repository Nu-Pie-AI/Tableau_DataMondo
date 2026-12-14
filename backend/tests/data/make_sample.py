"""Writes tests/data/sample.csv: 600 made-up orders, the same every time (seeded).

python tests/data/make_sample.py
"""

import csv
import datetime as dt
import random
from pathlib import Path

REGIONS = {"West": ["California", "Oregon", "Washington"], "East": ["New York", "Ohio"],
           "Central": ["Texas", "Illinois"], "South": ["Florida", "Georgia"]}  # fmt: skip
CATEGORIES = ["Furniture", "Office Supplies", "Technology"]


def main() -> None:
    rng = random.Random(7)
    start = dt.date(2023, 1, 1)
    rows = []
    for n in range(600):
        region = rng.choice(list(REGIONS))
        sales = round(rng.uniform(5, 2000), 2)
        rows.append({
            "Order ID": f"ORD-{10000 + n}",
            "Order Date": (start + dt.timedelta(days=rng.randrange(0, 1095))).isoformat(),
            "Region": region,
            "State": rng.choice(REGIONS[region]),
            "Category": rng.choice(CATEGORIES),
            "Sales": sales,
            "Profit": round(sales * rng.uniform(-0.3, 0.4), 2),
            "Quantity": rng.randint(1, 14),
            "Discount": "" if n % 50 == 0 else round(rng.choice([0, 0.1, 0.2]), 1),
        })  # fmt: skip
    path = Path(__file__).with_name("sample.csv")
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
