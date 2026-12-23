"""Who connects in block 3, read back from a stored run.

    uv run python library/block3_who_connects.py [recording]

1. the connection rate and the kWh a month per connection by fifth of homes, ranked by
   the home's own footprint and by its homestead's roofed area;
2. why the households that do not connect stay out, per draw: the upfront test (the fee
   plus the wiring the household pays, against its connection WTP), split into those
   above the plateau, who connect at no price, and those who value a connection below
   the price; and the monthly test (the cheapest level's bill against the monthly WTP);
3. the spread of the stored probabilities, which block 7's P50 set ranks.

Block 3 draws a household's connection WTP as the take-up curve inverted at a uniform draw keyed to
the household, the same curve for every household. The wealth score scales the monthly WTP alone,
and the appliance set is drawn without it.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from gisele.core import draws as keyed
from gisele.core.block3 import model as m

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "packages/web/example"  # the invented village's recorded study
BLOCK3 = re.compile(r"^/api/runs/([^/]+)/blocks/block3$")


@dataclass
class Homes:
    """The run's homes: the residential buildings with a household, as block 3 rows them."""

    run_id: str
    ids: np.ndarray
    households: np.ndarray  # the estimate
    fixed: np.ndarray  # a homestead's household: no jitter
    probability: np.ndarray  # stored: households connecting over households, across draws
    kwh_month: np.ndarray  # stored: the building's kWh a month, the mean over draws
    area: np.ndarray  # the home's own footprint, m2
    roofed: np.ndarray  # its homestead's buildings together, m2
    params: dict[str, Any]
    offer: dict[str, Any]
    bundle: dict[str, Any]


def _responses(folder: Path) -> dict[str, Path]:
    """The recorded answers by request path: each `<hash>.json` names its request's `url`
    (`scripts/record_example.py`), and `<hash>.gz` holds the body."""
    out: dict[str, Path] = {}
    for meta in folder.glob("*.json"):
        url = json.loads(meta.read_text()).get("url")
        if url:
            out[str(url)] = meta.with_suffix(".gz")
    return out


def _body(gz: Path) -> Any:
    return json.loads(gzip.decompress(gz.read_bytes()))


def _value(v: Any) -> Any:
    return v["value"] if isinstance(v, dict) and "value" in v else v


def load(folder: Path = EXAMPLE, bundle: str = "central") -> Homes:
    """The homes of the one run the folder recorded, from block 3 and block 2's buildings."""
    answers = _responses(folder)
    runs = sorted({mt.group(1) for p in answers if (mt := BLOCK3.match(p))})
    if len(runs) != 1:
        raise ValueError(f"expected one run's block 3 in {folder}, found {runs}")
    run_id = runs[0]
    b3 = _body(answers[f"/api/runs/{run_id}/blocks/block3"])
    layer = _body(answers[f"/api/runs/{run_id}/layers/block2/buildings"])
    props = {str(f["properties"]["id"]): f["properties"] for f in layer["features"]}
    roofed: dict[str, float] = {}
    for p in props.values():
        if p.get("homestead"):
            roofed[p["homestead"]] = roofed.get(p["homestead"], 0.0) + float(p["area_m2"] or 0)
    b = b3["bundles"][bundle]
    rows = [
        r
        for r in b["buildings"]
        if r["customer_class"] == "residential" and int(r["households"]) > 0
    ]
    ids = np.array([str(r["id"]) for r in rows])
    area = np.array([float(props[i]["area_m2"]) for i in ids])
    return Homes(
        run_id=run_id,
        ids=ids,
        households=np.array([int(r["households"]) for r in rows]),
        fixed=np.array(
            [str(props[i].get("households_rule") or "").startswith("homestead") for i in ids]
        ),
        probability=np.array([float(r["connection_probability"]) for r in rows]),
        kwh_month=np.array([float(r["kwh_day"]) for r in rows]) * 365.0 / 12.0,
        area=area,
        roofed=np.array(
            [roofed.get(str(props[i].get("homestead")), a) for i, a in zip(ids, area, strict=True)]
        ),
        params={k: _value(v) for k, v in b3["parameters"].items()},
        offer=b3["offer"],
        bundle=b,
    )


@dataclass
class Draws:
    """Block 3's connection draws for the homes, reproduced from their keys."""

    home: np.ndarray  # (slots,) the home each household slot belongs to
    u: np.ndarray  # (draws, slots) the uniform behind each household's connection WTP
    wtp: np.ndarray  # (draws, slots) its connection WTP, USD, -inf above the plateau
    active: np.ndarray  # (draws, slots) the household is there in the draw
    price: float  # the fee plus the wiring the household pays, USD
    plateau: float


def connection_draws(h: Homes) -> Draws:
    """The connection draws of every household, as `run_demand` keys them: a home has its
    households plus one slots, keyed by its id and the slot's rank, and its households move by
    one either way in a draw unless it is a homestead's."""
    p = {**m.DEFAULTS, **{k: h.params[k] for k in m.DEFAULTS if k in h.params}}
    seed = int(h.params["seed"])
    n_draws = int(h.bundle["plateau_check"]["draws"])
    homes = keyed.keys(h.ids)
    slots = h.households + 1
    rank = np.concatenate([np.arange(k) for k in slots])
    slot_keys = keyed.sub_keys(np.repeat(homes, slots), rank)
    home = np.repeat(np.arange(len(homes)), slots)
    u = keyed.KeyedDraws(seed, 3, "connection", slot_keys).random((n_draws, len(slot_keys)))
    # the households in each draw (`households_jitter`), one more or one fewer
    jit = float(p["households_jitter"])
    uh = keyed.KeyedDraws(seed, 3, "households", homes).random((n_draws, len(homes)))
    delta = np.where(uh < jit, -1, np.where(uh > 1 - jit, 1, 0))
    delta[:, h.fixed] = 0
    active = rank[None, :] < (h.households[None, :] + delta)[:, home]
    months = int(_value(h.offer.get("instalment_months")) or 0)
    wtp = m.wtp_at_quantile(u, p) * m.instalment_multiplier(months, p)
    return Draws(
        home=home,
        u=u,
        wtp=wtp,
        active=active,
        price=float(_value(h.offer["effective_price_usd"])),
        plateau=float(p["plateau"]),
    )


def reproduced_gap(h: Homes, d: Draws) -> float:
    """The largest gap between a home's stored probability and the reproduced share of its
    households that clear the upfront test, over the draws; zero where only that test decides
    (the monthly floor above the cheapest bill, the run offer-bound)."""
    conn = (d.wtp >= d.price) & d.active
    n = len(h.ids)
    cleared = np.bincount(d.home, weights=conn.sum(axis=0), minlength=n)
    there = np.bincount(d.home, weights=d.active.sum(axis=0), minlength=n)
    return float(np.abs(cleared / np.maximum(there, 1) - h.probability).max())


def monthly_cannot_bind(h: Homes) -> bool:
    """The monthly draw's floor clears the cheapest level's bill: no household fails the
    monthly test, whatever its wealth."""
    cheapest = float(h.offer["level_prices_usd_month"][0])
    return float(h.params["monthly_min_usd"]) >= cheapest


@dataclass
class Fifth:
    low: float
    high: float
    homes: int
    rate: float  # households connecting over households
    kwh_per_connection: float  # kWh a month per connected household


def fifths(h: Homes, by: np.ndarray) -> list[Fifth]:
    """The connection rate and the use per connection by fifth of homes on `by`."""
    cuts = np.quantile(by, [0.2, 0.4, 0.6, 0.8])
    group = np.searchsorted(cuts, by, side="right")
    out = []
    for k in range(5):
        s = group == k
        connected = float((h.probability[s] * h.households[s]).sum())
        out.append(
            Fifth(
                low=float(by[s].min()),
                high=float(by[s].max()),
                homes=int(s.sum()),
                rate=connected / float(h.households[s].sum()),
                kwh_per_connection=float(h.kwh_month[s].sum()) / connected,
            )
        )
    return out


@dataclass
class Reasons:
    """Per draw, the mean over the draws: households out, and why."""

    out: float
    above_plateau: float  # connect at no price
    under_price: float  # value a connection below the upfront price
    monthly: float | None  # fail the monthly test; None where it is not reproduced
    out_p10_p90: tuple[float, float]


def reasons(h: Homes, d: Draws) -> Reasons:
    out = d.active & (d.wtp < d.price)
    above = d.active & (d.u >= d.plateau)
    under = d.active & np.isfinite(d.wtp) & (d.wtp < d.price)
    per_draw = out.sum(axis=1)
    return Reasons(
        out=float(per_draw.mean()),
        above_plateau=float(above.sum(axis=1).mean()),
        under_price=float(under.sum(axis=1).mean()),
        monthly=0.0 if monthly_cannot_bind(h) else None,
        out_p10_p90=(float(np.percentile(per_draw, 10)), float(np.percentile(per_draw, 90))),
    )


def table(rows: list[Fifth], name: str) -> str:
    lines = [f"by {name}: fifth, m2, homes, connect, kWh a month per connection"]
    for i, r in enumerate(rows, 1):
        lines.append(
            f"  {i}  {r.low:6.1f} to {r.high:6.1f}  {r.homes:5d}  {r.rate:6.1%}  "
            f"{r.kwh_per_connection:5.2f}"
        )
    return "\n".join(lines)


def main(folder: Path = EXAMPLE) -> None:
    h = load(folder)
    d = connection_draws(h)
    print(f"run {h.run_id}: {len(h.ids):,} homes, {int(h.households.sum()):,} households")
    print(
        f"upfront price USD {d.price:g} against the connection draw; draws "
        f"{d.wtp.shape[0]}; largest gap to the stored probabilities {reproduced_gap(h, d):.4f}"
    )
    print(table(fifths(h, h.area), "own footprint"))
    print(table(fifths(h, h.roofed), "homestead roofed area"))
    r = reasons(h, d)
    monthly = "not reproduced" if r.monthly is None else f"{r.monthly:.0f}"
    print(
        f"out per draw, mean {r.out:.1f} (P10 to P90 {r.out_p10_p90[0]:.0f} to "
        f"{r.out_p10_p90[1]:.0f}): above the plateau {r.above_plateau:.1f}, below the "
        f"upfront price {r.under_price:.1f}; failing the monthly test {monthly}"
    )
    q = np.percentile(h.probability, [0, 10, 50, 90, 100])
    print("stored probabilities, min P10 P50 P90 max: " + " ".join(f"{x:.2f}" for x in q))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else EXAMPLE)
