"""Resolve supersession chains: which part number replaces which, and the latest one.

The supersession table lists, per material, ``Latest_SS`` and up to ten earlier numbers
(``1st_Supersede`` ... ``10th_Supersede``). Demand for an old number must be counted
under its latest number, or a renumbered part looks like one part dying and a new one
appearing with no history. The table is maintained by hand, so it has defects:

* **conflicts**: one number claims two different latest numbers in different rows,
* **loops**: A -> B -> A, so "latest" is undefined,
* **dangling**: a ``Latest_SS`` that is not itself a material anywhere.

This builds a graph (old number -> newer number), resolves each number to the end of its
chain, and reports every defect instead of silently picking one answer. The output is
meant for a gold table, ``gld_supersession_chain``.
"""

from __future__ import annotations

import networkx as nx
import pandas as pd

ORDINALS = ["1st", "2nd", "3rd"] + [f"{i}th" for i in range(4, 11)]


def _clean(v) -> str | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip()
    return s or None


def edges(df: pd.DataFrame) -> pd.DataFrame:
    """old -> new edges. Each row's chain is oldest -> ... -> Material -> Latest_SS."""
    chain_cols = [f"{o}_Supersede" for o in ORDINALS if f"{o}_Supersede" in df.columns]
    rows = []
    for _, r in df.iterrows():
        chain = [_clean(r.get(c)) for c in chain_cols] + [_clean(r.get("Material")), _clean(r.get("Latest_SS"))]
        chain = [c for c in chain if c]
        for old, new in zip(chain, chain[1:], strict=False):
            if old != new:
                rows.append({"old": old, "new": new, "source_material": _clean(r.get("Material"))})
    return pd.DataFrame(rows, columns=["old", "new", "source_material"]).drop_duplicates(["old", "new"])


def resolve(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """One row per part number: its latest number and chain length, plus a defect report."""
    e = edges(df)
    g = nx.DiGraph()
    g.add_nodes_from(_clean(m) for m in df["Material"] if _clean(m))
    g.add_edges_from(zip(e["old"], e["new"], strict=True))

    cycles = [sorted(c) for c in nx.simple_cycles(g)]
    in_cycle = {n for c in cycles for n in c}
    conflicts = {n: sorted(g.successors(n)) for n in g.nodes if g.out_degree(n) > 1}

    rows = []
    for n in g.nodes:
        status, latest, steps = "ok", n, 0
        if n in in_cycle:
            status, latest = "loop", None
        else:
            seen = {n}
            while g.out_degree(latest) == 1:
                nxt = next(iter(g.successors(latest)))
                if nxt in seen or nxt in in_cycle:
                    status, latest = "loop", None
                    break
                seen.add(nxt)
                latest, steps = nxt, steps + 1
            if status == "ok" and g.out_degree(latest) > 1:
                status = "conflict"  # the chain splits: two different replacements
        rows.append({"Material": n, "Latest_resolved": latest, "steps": steps, "status": status})
    out = pd.DataFrame(rows).sort_values("Material").reset_index(drop=True)

    stated = df.assign(Material=df["Material"].map(_clean), Latest_SS=df["Latest_SS"].map(_clean))
    merged = stated.merge(out, on="Material", how="left")
    disagree = merged[
        (merged["status"] == "ok") & merged["Latest_SS"].notna() & (merged["Latest_SS"] != merged["Latest_resolved"])
    ]
    materials = set(stated["Material"].dropna())
    dangling = sorted(set(stated["Latest_SS"].dropna()) - materials)
    report = {
        "part_numbers": int(g.number_of_nodes()),
        "renumbered": int((out["steps"] > 0).sum()),
        "loops": cycles[:20],
        "conflicts": dict(list(conflicts.items())[:20]),
        "stated_latest_disagrees_with_chain": disagree[["Material", "Latest_SS", "Latest_resolved"]]
        .head(20)
        .to_dict(orient="records"),
        "latest_not_a_material": dangling[:20],
        "counts": {
            "loops": len(cycles),
            "conflicts": len(conflicts),
            "disagreements": len(disagree),
            "dangling": len(dangling),
        },
    }
    return out, report
