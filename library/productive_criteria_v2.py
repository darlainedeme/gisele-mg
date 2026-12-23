"""Build the productive-use criteria table v2.

    uv run python library/productive_criteria_v2.py

Writes four tables under `packages/data/src/gisele/data/tables/`, versioned artefacts
the public bucket carries beside the catalogue:

- `productive_criteria_v2.csv`, one row per activity and criterion: its component
  (resource, market, demand, constraint), the site feature it reads, a declared
  normalising function (ramp, decay, class, flag), its parameters at low, central and
  high, an optional gate (min or max) with its threshold at low, central and high, its
  weight inside its component, what it scores when the feature is unknown, the source
  and the quality tag. A weight of zero removes the criterion, gate included.
- `productive_weights_v2.csv`, the weights of the three components per value-chain
  group, central and the two shifted sets.
- `productive_placement_v2.csv`, the placement rule of each activity.
- `productive_archetypes_v2.csv`, the seven community archetypes: their trigger clauses
  (clauses AND, alternatives inside a clause OR) and their member activities.

Functions: `ramp(a, b)` is 0 at or below a and 1 at or above b (reversed when a > b);
`decay(a)` is 0.5^(x / a), a the half-distance; `class` reads a step table
"threshold:score" (x at or below the threshold scores the score); `flag` scores
"true:score;false:score". Every value's source is on its row.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "packages/data/src/gisele/data/tables"
VERSION = "v2"
MS, OR, MC, AS = "measured SSA", "other region / indirect", "modelling convention", "ASSUMPTION"

ROWS: list[list[str]] = []


def crit(
    act: str,
    cid: str,
    component: str,
    feature: str,
    function: str,
    a: tuple = ("", "", ""),
    b: tuple = ("", "", ""),
    classes: str = "",
    gate: str = "",
    g: tuple = ("", "", ""),
    weight: float = 1.0,
    unknown: float = 0.5,
    unknown_gate: str = "pass",
    source: str = "",
    quality: str = AS,
) -> None:
    ROWS.append(
        [
            act,
            cid,
            component,
            feature,
            function,
            *map(_f, a),
            *map(_f, b),
            classes,
            gate,
            *map(_f, g),
            _f(weight),
            _f(unknown),
            unknown_gate,
            source,
            quality,
        ]
    )


def _f(x: object) -> str:
    if x == "" or x is None:
        return ""
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


# shared rules
def local_market(act: str, w: float = 1.0) -> None:
    crit(
        act,
        "town_10k",
        "market",
        "tt_10k_h",
        "decay",
        a=(2, 4, 8),
        weight=w,
        source="Nagler and Naude 2014 IZA DP 8008 p.17, a gentle gradient",
        quality=MS,
    )


def surplus_market(
    act: str, half: tuple = (3, 5, 7), feature: str = "tt_100k_h", w: float = 1.0, src: str = ""
) -> None:
    crit(
        act,
        "town_market",
        "market",
        feature,
        "decay",
        a=half,
        weight=w,
        source=src
        or "Dorosh et al. 2010, 2012: 45% of potential within 4 h of a city of 100,000, 5% beyond 8 h",
        quality=MS,
    )


def road_class(act: str, w: float = 1.0) -> None:
    crit(
        act,
        "road_access",
        "resource",
        "road_access_score",
        "ramp",
        a=(0, 0, 0),
        b=(1, 1, 1),
        weight=w,
        source="road class at the site, class{paved 1.0; unpaved all-weather 0.7; track 0.3}: direction from Abegaz and Ngoboka 2023, values ASSUMPTION",
        quality=AS,
    )


def households(
    act: str, a: tuple, b: tuple, w: float = 1.0, gate: bool = False, src: str = "", q: str = AS
) -> None:
    crit(
        act,
        "households",
        "demand",
        "households",
        "ramp",
        a=a,
        b=b,
        weight=w,
        gate="min" if gate else "",
        g=a if gate else ("", "", ""),
        source=src or "ASSUMPTION",
        quality=q,
    )


def wealth(act: str, w: float = 0.25) -> None:
    crit(
        act,
        "wealth",
        "demand",
        "rwi",
        "ramp",
        a=(-1.0, -1.0, -1.0),
        b=(0.5, 0.5, 0.5),
        weight=w,
        source="Nagler and Naude 2017: wealth raises enterprise operation; ramp ASSUMPTION (prototype 5.3)",
        quality=MS,
    )


def market_room(act: str, w: float = 1.0) -> None:
    # how much of the market the existing businesses of this type leave: 1 - existing / expected,
    # expected = households x the catalogue's units per 1,000 households (the households ramp
    # saturates above a few hundred households, so every service scored the same; prototype s6 point
    # 2)
    crit(
        act,
        "market_room",
        "demand",
        f"room_share.{act}",
        "ramp",
        a=(0, 0, 0),
        b=(1, 1, 1),
        weight=w,
        unknown=0.5,
        source="1 - existing / expected units, expected from the catalogue's units per 1,000 households; the existing count is block 4's layer one and the user's pins; ramp and weight ASSUMPTION",
        quality=AS,
    )


def mass(act: str, feature: str, w: float = 0.1) -> None:
    # CCG economic mass, at most a tenth of the market component; the ramp
    # runs from the median to the 95th percentile of Mozambique's DRE settlements
    crit(
        act,
        "economic_mass",
        "market",
        feature,
        "ramp",
        a=("p50", "p50", "p50"),
        b=("p95", "p95", "p95"),
        weight=w,
        unknown=0.0,
        source="Schlosser and Russell 2026 (CCG pre-release, CC BY 4.0), sector mass within 25 km; weight at most 0.1 of the market term",
        quality=AS,
    )


# -------------------------------------------------------------- A. village processing
MILL_HH = {"a": (100, 150, 200), "b": (200, 300, 450)}
for act, feat, gate_t, src in (
    (
        "hammer_mill",
        "staple_processed_t",
        (15, 30, 60),
        "throughput about 100 kg/day for about 300 days, CrossBoundary 2024 p.15; processed shares Farthing et al. 2023 SI Table SI-1",
    ),
    (
        "thresher_sheller",
        "maize_processed_t",
        (15, 30, 60),
        "the milling staple gate with maize only for shelling",
    ),
    (
        "grain_dryer",
        "cereal_processed_t",
        (15, 30, 60),
        "the milling staple gate with all cereals for drying",
    ),
    (
        "rice_huller",
        "rice_processed_t",
        (15, 30, 60),
        "the milling structure with rice only",
    ),
    (
        "cassava_grater",
        "cassava_processed_t",
        (40, 75, 150),
        "ASSUMPTION: 250 kg/day of fresh roots for 300 days (RMI20 Table 5, 2,500 kg/day at 9% use); the milling structure",
    ),
):
    crit(
        act,
        "staple",
        "resource",
        feat,
        "ramp",
        a=gate_t,
        b=tuple(4 * x for x in gate_t),
        weight=1.0,
        unknown=0.5,
        source=src + "; a score, not a gate; the ramp to four times the gate, ASSUMPTION",
        quality=MS if act == "hammer_mill" else AS,
    )
    crit(
        act,
        "cropland",
        "resource",
        "cropland_share_3km",
        "ramp",
        a=(0.05, 0.05, 0.05),
        b=(0.30, 0.30, 0.30),
        weight=1.0,
        source="demoted from a 20% gate to a score: ASSUMPTION",
        quality=AS,
    )
    households(
        act,
        MILL_HH["a"],
        MILL_HH["b"],
        gate=True,
        src="CrossBoundary 2024 p.4: one mill per 200 to 300 households",
        q=MS,
    )
    local_market(act)

# ------------------------------------------------------------------ B. surplus chains
o = "oil_expeller"
crit(
    o,
    "oilseed",
    "resource",
    "oilseed_processed_t",
    "ramp",
    a=(30, 60, 120),
    b=(120, 240, 480),
    gate="min",
    g=(30, 60, 120),
    unknown_gate="fail",
    source="expeller 150 to 200 kg/h, Farthing SI Table SI-4; 60 t = 150 kg/h for 4 h over 100 days, ASSUMPTION",
    quality=AS,
)
crit(
    o,
    "town_market",
    "market",
    "tt_20k_h",
    "decay",
    a=(1.5, 3, 5),
    source="scaled from Dorosh et al. 2010 to a town of 20,000, ASSUMPTION",
    quality=OR,
)
mass(o, "mass_cdef_25km")
households(o, (100, 100, 100), (300, 300, 300), src="shared structure with milling, ASSUMPTION")

for act in ("cold_room", "ice_maker", "fish_dryer"):
    crit(
        act,
        "fishable_water",
        "resource",
        "fishable_water_km",
        "decay",
        a=(0.5, 1, 2),
        gate="max",
        g=(5, 5, 5),
        weight=2.0,
        unknown_gate="fail",
        source="landing sites sit on the shore, PRODUSE Uganda p.98; distance from the polygon edge to the sea, a lake or a large river; values ASSUMPTION",
        quality=AS,
    )
    crit(
        act,
        "landing_evidence",
        "resource",
        "landing_evidence",
        "flag",
        classes="true:1;false:0.5",
        weight=1.0,
        source="a landing, harbour, pier, slipway or fish-market tag within 1 km, or 20% of buildings within 300 m of the shore; absence halves, never zeroes (archetype 1)",
        quality=AS,
    )
    crit(
        act,
        "town_50k",
        "market",
        "tt_50k_h",
        "decay",
        a=(2, 3, 5),
        gate="max",
        g=(8, 8, 8),
        source="PRODUSE Kiyindi and Ssenyi: 70 km from Kampala behind 35 to 40 km of dirt road, a working ice-and-truck chain; gate at 8 h",
        quality=MS,
    )
    households(
        act,
        (100, 100, 100),
        (500, 500, 500),
        src="ASSUMPTION: the landing matters more than the count",
    )

c = "milk_chiller"
crit(
    c,
    "cattle",
    "resource",
    "cattle_per_km2_5km",
    "ramp",
    a=(5, 8, 12),
    b=(15, 20, 30),
    gate="min",
    g=(5, 8, 12),
    unknown_gate="fail",
    source="derived: 0.87 L per head per day (Farthing: 43.2% dairy cows, 735 L/cow/yr, Zambia), half marketed, a 200 L/day chiller in 5 km needs about 6 head/km2",
    quality=MC,
)
crit(
    c,
    "town_50k",
    "market",
    "tt_50k_h",
    "decay",
    a=(1.5, 2, 3),
    gate="max",
    g=(4, 4, 4),
    source="Draaijer 2002 (collect within four hours); values ASSUMPTION",
    quality=AS,
)
mass(c, "mass_cdef_25km")
households(c, (100, 100, 100), (300, 300, 300), w=0.5, src="low weight, ASSUMPTION")

p = "irrigation_pump"
crit(
    p,
    "surface_water",
    "resource",
    "perennial_water_m",
    "class",
    classes="50:1;100:0.8;200:0.6;300:0.4;inf:0.2",
    gate="max",
    g=(500, 1000, 2000),
    unknown_gate="fail",
    source="Schmitter et al. 2018 Table 5 (score 5 under 50 m to 1 beyond 300 m); gate distance ASSUMPTION",
    quality=MC,
)
crit(
    p,
    "slope",
    "resource",
    "slope_pct",
    "class",
    classes="2:1;4:0.8;8:0.6;inf:0.3",
    gate="max",
    g=(5, 8, 12),
    source="Schmitter et al. 2018 Table 5, constraint above 8%",
    quality=MC,
)
crit(
    p,
    "cropland_at_water",
    "resource",
    "cropland_share_near_water",
    "ramp",
    a=(0.10, 0.10, 0.10),
    b=(0.40, 0.40, 0.40),
    gate="min",
    g=(0.10, 0.10, 0.10),
    unknown_gate="fail",
    source="WorldCover cropland within 1 km of the qualifying water, ASSUMPTION",
    quality=AS,
)
crit(
    p,
    "town_50k",
    "market",
    "tt_50k_h",
    "decay",
    a=(2, 3, 5),
    source="horticulture pays back (Wamalwa et al. 2022); scaled from Dorosh, ASSUMPTION",
    quality=OR,
)
households(p, (50, 50, 50), (200, 200, 200), w=0.5, src="low weight, ASSUMPTION")

s = "sawmill"
crit(
    s,
    "tree_cover",
    "resource",
    "tree_share_10km",
    "ramp",
    a=(0.15, 0.15, 0.15),
    b=(0.50, 0.50, 0.50),
    gate="min",
    g=(0.15, 0.30, 0.45),
    source="GFW's 30% canopy default does not transfer to WorldCover shares; kept for the sawmill only, ASSUMPTION",
    quality=MC,
)
crit(
    s,
    "town_20k",
    "market",
    "tt_20k_h",
    "decay",
    a=(2, 3, 5),
    source="ASSUMPTION",
    quality=AS,
)
households(s, (150, 150, 150), (600, 600, 600), w=0.5)
# Tree cover alone can't rank a sawmill top (the prototype's s6 point 5: miombo gives 54 to 56% tree
# cover almost everywhere). Three more tests:
crit(
    s,
    "truck_road",
    "constraint",
    "road_access_score",
    "ramp",
    a=(0, 0, 0),
    b=(1, 1, 1),
    gate="min",
    g=(0.3, 0.7, 1.0),
    unknown_gate="fail",
    source="logs come in and sawn timber leaves by truck: an unpaved all-weather road or better at the site (class paved 1.0, unpaved all-weather 0.7, track 0.3); gate ASSUMPTION, tagged default",
    quality=AS,
)
crit(
    s,
    "timber_buyers",
    "market",
    "timber_buyers_km",
    "decay",
    a=(10, 25, 50),
    weight=0.5,
    unknown=0.0,
    source="the nearest place that buys sawn timber, Overture places: hardware, building-supply and furniture stores and carpenters (Overture has no sawmill or lumber category in Mozambique); half-distance ASSUMPTION, tagged default",
    quality=AS,
)
crit(
    s,
    "forest_licence",
    "resource",
    "forest_licence",
    "flag",
    classes="true:1;false:0",
    weight=1.0,
    unknown=0.0,
    source="commercial harvest in Mozambique needs a simple licence or a forest concession (Lei n.o 10/99, Lei de Florestas e Fauna Bravia, and its regulation, Decreto n.o 12/2002); no open map of licences or concessions is read, so it counts only when the user confirms one with a pin; tagged default",
    quality=AS,
)

f = "feed_mill"
crit(
    f,
    "staple",
    "resource",
    "maize_processed_t",
    "ramp",
    a=(30, 60, 120),
    b=(120, 240, 480),
    gate="min",
    g=(30, 60, 120),
    unknown_gate="fail",
    source="ASSUMPTION: maize for feed, the oil press's structure",
    quality=AS,
)
crit(
    f,
    "town_20k",
    "market",
    "tt_20k_h",
    "decay",
    a=(1.5, 3, 5),
    source="ASSUMPTION, as the oil press",
    quality=AS,
)
households(f, (300, 300, 300), (1000, 1000, 1000))

# --------------------------------------------------------- C. local trade and services
for act, lo_hi in (
    ("shop", ((100, 100, 100), (400, 400, 400))),
    ("bar_restaurant", ((100, 100, 100), (400, 400, 400))),
    ("barber", ((100, 100, 100), (400, 400, 400))),
    ("hair_salon", ((100, 100, 100), (400, 400, 400))),
    ("tailoring", ((100, 100, 100), (400, 400, 400))),
    ("cinema_tv", ((150, 150, 150), (600, 600, 600))),
    ("chest_freezer", ((100, 100, 100), (400, 400, 400))),
    ("egg_incubator", ((100, 100, 100), (400, 400, 400))),
    ("poultry_brooder", ((100, 100, 100), (400, 400, 400))),
    ("welding", ((150, 150, 150), (600, 600, 600))),
    ("carpentry", ((150, 150, 150), (600, 600, 600))),
    ("brick_press", ((300, 300, 300), (1000, 1000, 1000))),
    ("soap_making", ((300, 300, 300), (1000, 1000, 1000))),
    ("bakery", ((300, 300, 300), (1000, 1000, 1000))),
    ("agro_input_shop", ((150, 150, 150), (600, 600, 600))),
):
    src = (
        "PRODUSE Uganda: wood and metal manufacturing 9% of non-primary firms (p.99); ramp ASSUMPTION"
        if act == "carpentry"
        else "ASSUMPTION"
    )
    households(act, lo_hi[0], lo_hi[1], w=0.75, src=src, q=MS if act == "carpentry" else AS)
    wealth(act)
    local_market(act)
    mass(act, "mass_ghijklm_25km")
    market_room(act)
    if act not in ("carpentry",):
        road_class(act)
crit(
    "agro_input_shop",
    "cropland",
    "resource",
    "cropland_share_5km",
    "ramp",
    a=(0.05, 0.05, 0.05),
    b=(0.30, 0.30, 0.30),
    source="ASSUMPTION: farm inputs sell where fields are",
    quality=AS,
)

for act, gate in (("phone_charging", 0.4), ("mobile_money", 0.8)):
    crit(
        act,
        "coverage",
        "resource",
        "coverage_score",
        "ramp",
        a=(0, 0, 0),
        b=(1, 1, 1),
        gate="min",
        g=(gate, gate, gate),
        unknown=0.8,
        source="class{none 0; 2G 0.4; 3G 0.8; 4G 1.0}, gate 2G for charging, 3G for digital; Abegaz and Ngoboka 2023 (direction); unknown scores 3G, ASSUMPTION",
        quality=AS,
    )
    households(
        act,
        (100, 100, 100),
        (400, 400, 400),
        w=0.75,
        src="Nagler and Naude 2017 (direction); ramp ASSUMPTION",
        q=MS,
    )
    wealth(act)
    local_market(act)
    market_room(act)

w = "water_kiosk"
crit(
    w,
    "water_need",
    "resource",
    "water_point_distance_m",
    "ramp",
    a=(250, 250, 250),
    b=(1000, 1000, 1000),
    gate="min",
    g=(250, 500, 750),
    unknown=0.5,
    unknown_gate="pass",
    source="WHO/UNICEF JMP basic service, 30-minute round trip; the household-weighted median distance; unknown scores 0.5, never absent",
    quality=AS,
)
households(w, (150, 150, 150), (500, 500, 500), src="ASSUMPTION")
local_market(w)

# ------------------------------------------------------------------------ D. hospitality
gh = "guest_house"
crit(
    gh,
    "through_traffic",
    "market",
    "road_class_score",
    "ramp",
    a=(0, 0, 0),
    b=(1, 1, 1),
    weight=1.0,
    source="class{primary or trunk 1.0; secondary 0.7; tertiary 0.3; other 0}; PRODUSE pp.129-130 names transit traffic; values ASSUMPTION",
    quality=AS,
)
crit(
    gh,
    "attraction",
    "resource",
    "attraction_score",
    "ramp",
    a=(0, 0, 0),
    b=(1, 1, 1),
    source="protected area or lake shore within 10 km 1.0, a marketplace 0.5; PRODUSE Uganda p.99; ASSUMPTION",
    quality=AS,
)
households(gh, (300, 300, 300), (1000, 1000, 1000), w=0.5, src="low weight, ASSUMPTION")

# ------------------------------------------------------------------------- constraints
for act in sorted({r_[0] for r_ in ROWS}):
    crit(
        act,
        "protected",
        "constraint",
        "protected_share",
        "flag",
        classes="",
        gate="max",
        g=(0.99, 0.99, 0.99),
        weight=1.0,
        unknown_gate="pass",
        source="a polygon wholly inside a protected area supports no new activity; placement also moves out of protected land",
        quality=AS,
    )

# --------------------------------------------------------------- archetype strength
# Sept: the fishing trigger fires on 85% of the settlements within 1 km of fishable
# water, so the page ranks them by strength and shows it, to tell a fishing village from
# one that is merely by the water). The strength is the weighted mean of the terms; an
# archetype without terms keeps the mean score of its member activities.
fa = "archetype.fishing"
crit(
    fa,
    "water",
    "strength",
    "fishable_water_km",
    "decay",
    a=(0.25, 0.5, 1.0),
    source="the settlement's edge to fishable water; half-distance ASSUMPTION, tagged default",
    quality=AS,
)
crit(
    fa,
    "shore",
    "strength",
    "shore_building_share",
    "ramp",
    a=(0, 0, 0),
    b=(0.3, 0.5, 0.7),
    source="the share of buildings within 300 m of fishable water: how much of the settlement lives on the shore; ramp ASSUMPTION, tagged default",
    quality=AS,
)
crit(
    fa,
    "landing",
    "strength",
    "landing_tag",
    "flag",
    classes="true:1;false:0",
    weight=0.5,
    unknown=0.0,
    source="a pier, quay, slipway, fish market or port within 1 km (OSM tags through Overture, AfTS-Db ports); half weight because tags are sparse (2 of 5 known fishing places have one); ASSUMPTION, tagged default",
    quality=AS,
)
crit(
    fa,
    "market",
    "strength",
    "tt_50k_h",
    "decay",
    a=(2, 3, 5),
    source="fresh fish needs a market: travel time to a town of 50,000; PRODUSE's Kiyindi and Ssenyi lie 35 to 40 km of dirt road from the highway; half-distance ASSUMPTION, tagged default",
    quality=AS,
)

crit(
    fa,
    "size",
    "strength",
    "fishing_vessels",
    "ramp",
    a=(0, 0, 0),
    b=(10, 27, 60),
    source="the boats the settlement supports (households x persons per household over 42 people a boat, Medard et al.), full at Mozambique's average fishing centre, 27 boats (42,723 vessels over 1,600 centres, 2022 artisanal census; 10 and 60 the band); a 27-building spot must not rank near the top; ramp tagged default",
    quality=AS,
)

# ------------------------------------------------------------------------------ weights
WEIGHTS = [
    (
        "village",
        0.30,
        0.10,
        0.60,
        "ASSUMPTION: the product is eaten locally; one mill per 200 to 300 households",
    ),
    (
        "surplus",
        0.45,
        0.35,
        0.20,
        "ASSUMPTION: volume from the resource, value from the route to market",
    ),
    (
        "local",
        0.10,
        0.20,
        0.70,
        "ASSUMPTION: serves the local economy (Nagler and Naude)",
    ),
    ("hospitality", 0.20, 0.50, 0.30, "ASSUMPTION: through traffic dominates"),
]

# ---------------------------------------------------------------------------- placement
PLACEMENT = {
    "hammer_mill": (
        "roadside",
        "nearest commercial cluster to the main road, kept (PRODUSE p.108)",
    ),
    "cassava_grater": ("roadside", "as milling"),
    "rice_huller": ("roadside", "as milling"),
    "thresher_sheller": ("field_edge", "ASSUMPTION: at the fields, harvest-season work"),
    "grain_dryer": ("roadside", "as milling"),
    "oil_expeller": ("roadside", "as milling"),
    "feed_mill": ("roadside", "ASSUMPTION"),
    "cold_room": ("landing_site", "near the market or landing site"),
    "ice_maker": ("landing_site", "near the market or landing site"),
    "fish_dryer": ("landing_site", "ASSUMPTION: at the landing"),
    "chest_freezer": ("market_cluster", "ASSUMPTION: in a shop"),
    "milk_chiller": ("roadside", "roadside"),
    "egg_incubator": ("centre_of_gravity", "ASSUMPTION: home-based"),
    "poultry_brooder": ("centre_of_gravity", "ASSUMPTION: home-based"),
    "irrigation_pump": ("field_edge", "on the field edge nearest the water"),
    "water_kiosk": (
        "centre_of_gravity",
        "settlement centre, as the demand-weighted centre of gravity",
    ),
    "welding": ("roadside", "ASSUMPTION"),
    "carpentry": ("roadside", "roadside"),
    "sawmill": ("roadside", "roadside"),
    "brick_press": ("roadside", "ASSUMPTION"),
    "soap_making": ("market_cluster", "ASSUMPTION"),
    "bakery": ("market_cluster", "ASSUMPTION"),
    "barber": ("market_cluster", "existing shop cluster"),
    "hair_salon": ("market_cluster", "existing shop cluster"),
    "tailoring": ("market_cluster", "existing shop cluster"),
    "phone_charging": ("market_cluster", "existing shop cluster"),
    "mobile_money": ("market_cluster", "existing shop cluster"),
    "bar_restaurant": ("market_cluster", "ASSUMPTION"),
    "shop": ("market_cluster", "ASSUMPTION"),
    "agro_input_shop": ("roadside", "ASSUMPTION"),
    "cinema_tv": ("market_cluster", "ASSUMPTION"),
    "guest_house": ("roadside", "roadside"),
}

# --------------------------------------------------------------------------- archetypes
# id, name, clause, feature, op, low, central, high, source, quality
ARCH: list[tuple] = [
    (
        "fishing",
        "Fishing landing site with cold chain",
        1,
        "fishable_water_km",
        "max",
        0.5,
        1,
        2,
        "polygon edge within 0.5 / 1 / 2 km of the sea, a lake or a large river; PRODUSE p.98, values ASSUMPTION",
        AS,
    ),
    # A landing tag and the shore share score (the member activities' landing criterion), never
    # gate: OSM maps few landings, and the tag missed known fishing beaches. Fishable water
    # within reach and a market trigger it
    (
        "fishing",
        "",
        2,
        "tt_50k_h",
        "max",
        4,
        6,
        8,
        "PRODUSE Kiyindi and Ssenyi must pass",
        MS,
    ),
    (
        "agro_hub",
        "Agro-processing hub",
        1,
        "staple_processed_t",
        "min",
        60,
        60,
        60,
        "the milling staple gate at its high setting",
        MS,
    ),
    ("agro_hub", "", 2, "cropland_share_5km", "min", 0.20, 0.30, 0.40, "ASSUMPTION", AS),
    (
        "agro_hub",
        "",
        3,
        "households",
        "min",
        300,
        450,
        600,
        "CrossBoundary 2024: enough for more than one mill",
        MS,
    ),
    (
        "agro_hub",
        "",
        4,
        "tt_20k_h",
        "max",
        1.5,
        2,
        3,
        "Dorosh (direction); ASSUMPTION",
        OR,
    ),
    (
        "trading_centre",
        "Trading centre",
        1,
        "marketplace",
        "true",
        "",
        "",
        "",
        "a marketplace tag",
        AS,
    ),
    (
        "trading_centre",
        "",
        1,
        "commercial_buildings",
        "min",
        5,
        10,
        20,
        "or commercial buildings from block 2; counts ASSUMPTION",
        AS,
    ),
    (
        "trading_centre",
        "",
        2,
        "road_class_score",
        "min",
        0.3,
        0.3,
        0.3,
        "on a primary, secondary or tertiary road; PRODUSE pp.129-130; Nagler and Naude",
        AS,
    ),
    (
        "dairy",
        "Agro-pastoral and dairy",
        1,
        "cattle_per_km2_5km",
        "min",
        8,
        12,
        20,
        "derived from cattle density, ASSUMPTION",
        MC,
    ),
    ("dairy", "", 2, "tt_50k_h", "max", 3, 4, 5, "Draaijer 2002; ASSUMPTION", AS),
    (
        "irrigation",
        "Irrigation cluster",
        1,
        "cropland_share_near_water",
        "min",
        0.10,
        0.10,
        0.10,
        "cropland at least 10% within 1 km of perennial surface water (Schmitter et al. 2018)",
        MC,
    ),
    (
        "irrigation",
        "",
        1,
        "groundwater_ok",
        "true",
        "",
        "",
        "",
        "or groundwater within 25 m at 0.1 L/s or more",
        MC,
    ),
    (
        "irrigation",
        "",
        2,
        "slope_pct",
        "max",
        5,
        8,
        12,
        "Schmitter et al. 2018 Table 5",
        MC,
    ),
    (
        "irrigation",
        "",
        3,
        "tt_50k_h",
        "max",
        2,
        3,
        5,
        "Wamalwa et al. 2022; ASSUMPTION",
        OR,
    ),
    (
        "peri_urban",
        "Peri-urban services",
        1,
        "tt_10k_h",
        "max",
        0.333,
        0.5,
        0.75,
        "20 / 30 / 45 minutes; Weiss et al. 2018 says an hour is too common to tell places apart",
        AS,
    ),
    (
        "peri_urban",
        "",
        2,
        "building_density_pctile",
        "min",
        0.75,
        0.75,
        0.75,
        "above the national 75th percentile of rural settlements (DRE Atlas)",
        AS,
    ),
    (
        "mining",
        "Mining-adjacent",
        1,
        "industrial_mine_km",
        "max",
        10,
        20,
        50,
        "Kotsadam and Tolonen 2016: effects gone at 50 km; industrial mines only, user-confirmed; quarries and artisanal sites a prompt",
        MS,
    ),
]
MEMBERS = {
    "fishing": ("ice_maker", "cold_room", "chest_freezer", "fish_dryer", "phone_charging"),
    "agro_hub": ("hammer_mill", "oil_expeller", "grain_dryer", "feed_mill", "thresher_sheller"),
    "trading_centre": (
        "shop",
        "bar_restaurant",
        "phone_charging",
        "hair_salon",
        "tailoring",
        "guest_house",
        "mobile_money",
    ),
    "dairy": ("milk_chiller", "feed_mill", "water_kiosk", "vaccine_fridge"),
    "irrigation": ("irrigation_pump", "cold_room"),
    "peri_urban": ("welding", "carpentry", "mobile_money", "phone_charging", "bakery"),
    "mining": ("welding", "bar_restaurant", "guest_house", "mine_anchor"),
}


def main() -> None:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(
        [
            "activity_id",
            "criterion_id",
            "component",
            "feature",
            "function",
            "a_low",
            "a_central",
            "a_high",
            "b_low",
            "b_central",
            "b_high",
            "classes",
            "gate",
            "g_low",
            "g_central",
            "g_high",
            "weight",
            "unknown_score",
            "unknown_gate",
            "source",
            "quality",
        ]
    )
    for row in sorted(
        ROWS,
        key=lambda r_: (
            r_[0],
            ["resource", "market", "demand", "constraint", "strength"].index(r_[2]),
            r_[1],
        ),
    ):
        wr.writerow(row)
    (OUT / f"productive_criteria_{VERSION}.csv").write_text(buf.getvalue(), "utf-8")

    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(["group", "set", "w_resource", "w_market", "w_demand", "source", "quality"])
    for g_, r_, m_, d_, src in WEIGHTS:
        wr.writerow([g_, "central", r_, m_, d_, src, AS])
        wr.writerow(
            [
                g_,
                "high_market",
                r_,
                round(m_ + 0.1, 2),
                round(d_ - 0.1, 2),
                "0.10 shifted from demand to market",
                AS,
            ]
        )
        wr.writerow(
            [
                g_,
                "low_market",
                r_,
                round(max(m_ - 0.1, 0.0), 2),
                round(d_ + min(0.1, m_), 2),
                "0.10 shifted from market to demand",
                AS,
            ]
        )
    (OUT / f"productive_weights_{VERSION}.csv").write_text(buf.getvalue(), "utf-8")

    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(["activity_id", "rule", "source"])
    for act, (rule, src) in sorted(PLACEMENT.items()):
        wr.writerow([act, rule, src])
    (OUT / f"productive_placement_{VERSION}.csv").write_text(buf.getvalue(), "utf-8")

    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(
        [
            "archetype_id",
            "name",
            "clause",
            "feature",
            "op",
            "low",
            "central",
            "high",
            "members",
            "source",
            "quality",
        ]
    )
    names = {a[0]: a[1] for a in ARCH if a[1]}
    for a in ARCH:
        wr.writerow(
            [
                a[0],
                names[a[0]],
                a[2],
                a[3],
                a[4],
                _f(a[5]),
                _f(a[6]),
                _f(a[7]),
                ";".join(MEMBERS[a[0]]),
                a[8],
                a[9],
            ]
        )
    (OUT / f"productive_archetypes_{VERSION}.csv").write_text(buf.getvalue(), "utf-8")
    print(
        f"{len(ROWS)} criteria rows over {len({r_[0] for r_ in ROWS})} activities, "
        f"{sum(1 for r_ in ROWS if r_[-1] == AS)} tagged ASSUMPTION; {len(ARCH)} archetype clauses"
    )


if __name__ == "__main__":
    main()
