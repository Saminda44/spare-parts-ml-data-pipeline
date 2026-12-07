"""A small, consistent demo world in the shape of the gold layer, with realistic defects.

Real SAP exports cannot be published, so this generates tables with the same names and
columns as the gold layer: dealers, parts (with supersession chains), dealer order lines,
stock position with open orders, and motorcycle sales. Every downstream project in the
portfolio can run on it, so the whole chain runs end to end on one dataset.

Defects are planted on purpose, the kinds real exports have:
* duplicated order lines (an export run twice),
* a negative order quantity and an unreadable date,
* orders from a dealer code missing from the dealer list,
* a supersession loop (A -> B -> A) and a conflict (one part, two replacements).

``run_checks --fix`` must find every one of them.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

NOUNS = [
    ("PAD, BRAKE", "FRONT BRAKE"),
    ("FILTER, OIL", "ENGINE OIL"),
    ("LEVER, CLUTCH", "HANDLEBAR"),
    ("CHAIN, DRIVE", "DRIVE"),
    ("PLATE, FRICTION", "CLUTCH"),
    ("COVER, SIDE (RED)", "BODY"),
    ("PISTON", "CRANKSHAFT & PISTON"),
    ("GASKET, CYLINDER HEAD", "CYLINDER HEAD"),
    ("MIRROR, REAR VIEW", "HANDLEBAR"),
    ("ELEMENT, AIR CLEANER", "INTAKE"),
    ("SPROCKET, DRIVEN", "DRIVE"),
    ("EMBLEM", "FUEL TANK"),
]
PROVINCES = ["Western", "Central", "Southern", "Northern", "Eastern", "North Western", "Sabaragamuwa", "Uva"]


def _pn(rng, i: int) -> str:
    return f"D{i % 97:02d}{chr(65 + i % 26)}-{rng.integers(10000, 99999)}-00"


def generate(n_parts: int = 300, seed: int = 21, defects: bool = True) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    dealers = pd.DataFrame(
        {
            "Dealer_Code": [f"{100000 + i}" for i in range(60)],
            "Dealer_Name": [f"Demo Motors {i:02d}" for i in range(60)],
            "Province": rng.choice(PROVINCES, 60),
            "Type": np.where(np.arange(60) < 50, "MC", "OBM"),
        }
    )

    # Parts, 10% renumbered once: orders before the switch use the old number.
    latest = [_pn(rng, i) for i in range(n_parts)]
    nouns = [NOUNS[i % len(NOUNS)] for i in range(n_parts)]
    price = np.round(np.exp(rng.normal(7.3, 1.0, n_parts)), 2)
    renumbered = rng.random(n_parts) < 0.10
    old = [(_pn(rng, 10_000 + i) if r else None) for i, r in enumerate(renumbered)]
    switch = pd.Period("2025-01", "M")

    months = pd.period_range("2023-01", "2026-08", freq="M")
    p_occ = np.where(rng.random(n_parts) < 0.4, rng.uniform(0.7, 1.0, n_parts), rng.uniform(0.15, 0.7, n_parts))
    size = np.exp(rng.normal(1.6, 0.9, n_parts))
    lines, doc = [], 5_000_000
    for i in range(n_parts):
        for m in months:
            if rng.random() >= p_occ[i]:
                continue
            qty = int(max(1, round(rng.gamma(2.0, size[i] / 2.0))))
            material = old[i] if (old[i] and m < switch) else latest[i]
            doc += 1
            confirmed = qty if rng.random() > 0.15 else int(qty * rng.uniform(0, 0.8))
            dealer = dealers.iloc[rng.integers(0, 50)]
            lines.append(
                {
                    "Sales_Document": str(doc),
                    "Material": material,
                    "Material_Description": nouns[i][0],
                    "Material_Type": "MC Spareparts",
                    "Order_Quantity_Item": f"{qty:,}",
                    "Confirmed_Quantity_Item": f"{confirmed:,}",
                    "Lost_Quantity_Item": qty - confirmed,
                    "Net_Price": price[i],
                    "Lost_Value_Item": round((qty - confirmed) * price[i], 2),
                    "Sales_Type": str(rng.choice(["Sale", "Credit", "Cash"], p=[0.6, 0.3, 0.1])),
                    "Sold-to_Party": dealer["Dealer_Code"],
                    "Type": "MC",
                    "Province": dealer["Province"],
                    "Document_Date": str((m.start_time + pd.Timedelta(days=int(rng.integers(0, 28)))).date()),
                }
            )
            if rng.random() < 0.02:
                doc += 1
                lines.append({**lines[-1], "Sales_Document": str(doc), "Sales_Type": "Returned"})
    orders = pd.DataFrame(lines)

    stock = pd.DataFrame(
        {
            "Material": latest,
            "Latest_SS": latest,
            "Material_description": [n[0] for n in nouns],
            "Material_Group": [n[1] for n in nouns],
            "1st_Supersede": old,
            "Unrestricted": np.round(size * p_occ * rng.uniform(0, 4, n_parts)),
            "Sep_2026": np.where(rng.random(n_parts) < 0.3, np.round(size * 2), 0),
            "Nov_2026": np.where(rng.random(n_parts) < 0.3, np.round(size * 2), 0),
        }
    )

    sales_rows, vin = [], 0
    fam_base = {"CITY 110": 300, "CITY 125": 180, "SPORT 155": 70, "SCOOT 125": 90}
    for fam, base in fam_base.items():
        for m in pd.period_range("2016-01", "2026-08", freq="M"):
            n = rng.poisson(base * (1 + 0.15 * np.sin(2 * np.pi * (m.month - 3) / 12)) * 1.03 ** (m.year - 2016))
            for _ in range(n):
                vin += 1
                sales_rows.append(
                    {
                        "Billing_Date": str((m.start_time + pd.Timedelta(days=int(rng.integers(0, 28)))).date()),
                        "Year": m.year,
                        "Month": m.month,
                        "Model": fam.replace(" ", ""),
                        "Model_Family": fam,
                        "VIN": f"DEMOVIN{vin:09d}",
                        "SlsVolQty": 1.0,
                    }
                )
    unit_sales = pd.DataFrame(sales_rows)

    if defects:
        orders = pd.concat([orders, orders.sample(15, random_state=1)], ignore_index=True)  # export run twice
        orders.loc[3, "Order_Quantity_Item"] = "-4"
        orders.loc[7, "Document_Date"] = "2026-13-45"
        orders.loc[orders.sample(25, random_state=2).index, "Sold-to_Party"] = "999999"  # unknown dealer
        a, b = latest[0], latest[1]
        stock.loc[0, "Latest_SS"] = b  # a -> b ...
        stock.loc[1, "Latest_SS"] = a  # ... and b -> a: a loop, so "latest" is undefined
        shared = _pn(rng, 99_999)
        stock.loc[2, "1st_Supersede"] = shared  # one old number replaced by two different
        stock.loc[3, "1st_Supersede"] = shared  # parts: a conflict
    return {
        "dealers": dealers,
        "gld_mc_spareparts_orders": orders,
        "gld_stock_position": stock,
        "gld_unit_sales": unit_sales,
    }
