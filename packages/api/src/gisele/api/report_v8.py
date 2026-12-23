"""v8's pages, each edition in its own order.

Each page: its key (its id on the page), the section it belongs to, its title, and whether it is an
annex page. Written from the posted table by a script, never by hand."""

from __future__ import annotations

PLANNER: tuple[tuple[str, str, str, bool], ...] = (
    ("decision", "The decision", "Affordable access needs capital and operating support.", False),
    ("guide", "Reading the report", "Choose your reading path", False),
    ("place", "Site and context", "Understand the place before the plant", False),
    ("grid-geography", "Site and context", "Three grid signals, three different meanings", False),
    ("alternatives", "Access and public value", "Which access option fits the service?", False),
    ("twin", "Community", "A community, not a dot on a map", False),
    ("land", "Site and context", "Read the land and the routes separately", False),
    ("people", "Community", "How many people are represented?", False),
    ("wealth", "Community", "What can households afford?", False),
    ("demand", "Demand", "Where will electricity be used?", False),
    ("appliances", "Demand", "See the appliances behind demand", False),
    ("facilities", "Demand", "Protect services people rely on", False),
    (
        "productive",
        "Productive-use potential",
        "Separate existing enterprise from potential",
        False,
    ),
    (
        "business-cases",
        "Productive-use potential",
        "Which activities merit a real business interview?",
        False,
    ),
    ("resources", "Resource and supply", "Four resources, four separate screens", False),
    ("sun", "Resource / Sun", "Sun: strong resource, seasonal output", False),
    ("wind", "Resource / Wind", "Wind: the tower height matters", False),
    ("water", "Resource / Water", "Water: a proposed reach can still fail", False),
    ("biomass", "Resource / Biomass", "Biomass: verify fuel, not just tonnes", False),
    ("season", "Resource / Biomass season", "Biomass: the season constrains the plant", False),
    ("powerhouse", "Plant and site", "Locate the power house, then design the compound", False),
    ("plants", "Supply", "One grant plant, one detailed plant", False),
    ("dispatch", "Supply", "See how the plant serves the load", False),
    ("service", "Supply and reliability", "Energy balance is one part of service", False),
    ("network", "Network", "Compare the networks before comparing their price", False),
    ("checks", "Network", "What holds, and what needs engineering?", False),
    ("costs", "Costs", "Keep the capital bill and running cost distinct", False),
    ("finance", "Finance", "Who pays for continuing service?", False),
    ("bankability", "Finance", "Returns, debt capacity and funding conditions", False),
    ("funding", "Finance", "Fund the gap before the grant arrives", False),
    ("cash", "Finance", "Follow money across the project life", False),
    ("stress", "Finance and uncertainty", "What breaks the investment case?", False),
    ("risks", "Risks", "Turn uncertainty into checks and conditions", False),
    ("field", "Field plan", "What should the field team do first?", False),
    ("field-priority", "Field plan", "Ask the questions that can change the decision", False),
    (
        "policy",
        "Policy and delivery",
        "Connect the study to real permissions and programmes",
        False,
    ),
    ("context-annex", "Context evidence", "Annex 1 / Settlement change", True),
    ("context-annex-b", "Context evidence", "Annex 1 / People and vegetation", True),
    ("wealth-annex", "Context evidence", "Annex 1 / Wealth rank histograms", True),
    ("demand-annex", "Demand evidence", "Annex 2 / Demand cases and profiles", True),
    ("appliance-annex", "Demand evidence", "Annex 2 / Appliance and group evidence", True),
    ("productive-annex", "Productive-use evidence", "Annex 3 / Service business cases", True),
    (
        "productive-billing",
        "Productive-use evidence",
        "Annex 3 / Productive electricity and receipts",
        True,
    ),
    ("resource-annex", "Resource evidence", "Annex 4 / Candidate plots and exclusions", True),
    ("supply-annex", "Supply evidence", "Annex 4 / Monthly supply balance", True),
    ("access-annex", "Access evidence", "Annex 5 / Regional access and destinations", True),
    ("network-annex", "Network evidence", "Annex 6 / Circuit bill and feeder walk", True),
    ("network-options", "Network evidence", "Annex 6 / LV or MV and feeder evidence", True),
    ("finance-annex", "Finance evidence", "Annex 7 / Annual cash account", True),
    ("finance-stress-annex", "Finance evidence", "Annex 7 / Sensitivity and stress evidence", True),
    ("finance-ratios", "Finance evidence", "Annex 7 / Detailed-case financial ratios", True),
    ("risk-annex", "Risk evidence", "Annex 7 / Environmental and social screen", True),
    ("risk-register-1", "Risk evidence", "Annex 7 / Complete risk register", True),
    ("risk-register-7", "Risk evidence", "Annex 7 / Complete risk register", True),
    ("risk-register-13", "Risk evidence", "Annex 7 / Complete risk register", True),
    ("risk-register-19", "Risk evidence", "Annex 7 / Complete risk register", True),
    ("field-annex", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-annex-8", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-annex-15", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-annex-22", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-annex-29", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-budget", "Field evidence", "Annex 8 / Budget, schedule and returns", True),
    ("portfolio-annex", "Report scope", "Annex 9 / Selection and portfolio boundary", True),
    ("passport", "Reproducibility", "Annex 9 / Run passport and local choices", True),
    ("sources-annex", "Reproducibility", "Annex 9 / Sources and dataset versions", True),
    ("sources-annex-13", "Reproducibility", "Annex 9 / Sources and dataset versions", True),
    ("sources-annex-25", "Reproducibility", "Annex 9 / Sources and dataset versions", True),
    ("step-versions", "Reproducibility", "Annex 9 / Engine and output versions", True),
    ("switches-0", "Reproducibility", "Annex 9 / Study options record", True),
    ("switches-19", "Reproducibility", "Annex 9 / Study options record", True),
    ("switches-38", "Reproducibility", "Annex 9 / Study options record", True),
    ("switches-57", "Reproducibility", "Annex 9 / Study options record", True),
    ("switches-76", "Reproducibility", "Annex 9 / Study options record", True),
    ("limits", "Evidence limits", "Annex 9 / Reconciliation and credits", True),
)

INVESTOR: tuple[tuple[str, str, str, bool], ...] = (
    (
        "decision",
        "The decision",
        "A capital grant alone does not make this site investable.",
        False,
    ),
    ("guide", "Reading the report", "Choose your reading path", False),
    ("finance", "Finance", "Who pays for continuing service?", False),
    ("bankability", "Finance", "Returns, debt capacity and funding conditions", False),
    ("funding", "Finance", "Fund the gap before the grant arrives", False),
    ("cash", "Finance", "Follow money across the project life", False),
    ("stress", "Finance and uncertainty", "What breaks the investment case?", False),
    (
        "productive",
        "Productive-use potential",
        "Separate existing enterprise from potential",
        False,
    ),
    (
        "business-cases",
        "Productive-use potential",
        "Which activities merit a real business interview?",
        False,
    ),
    ("demand", "Demand", "Where will electricity be used?", False),
    ("appliances", "Demand", "See the appliances behind demand", False),
    ("facilities", "Demand", "Protect services people rely on", False),
    ("plants", "Supply", "One grant plant, one detailed plant", False),
    ("costs", "Costs", "Keep the capital bill and running cost distinct", False),
    ("network", "Network", "Compare the networks before comparing their price", False),
    ("checks", "Network", "What holds, and what needs engineering?", False),
    ("place", "Site and context", "Understand the place before the plant", False),
    ("grid-geography", "Site and context", "Three grid signals, three different meanings", False),
    ("alternatives", "Access and public value", "Which access option fits the service?", False),
    ("twin", "Community", "A community, not a dot on a map", False),
    ("land", "Site and context", "Read the land and the routes separately", False),
    ("people", "Community", "How many people are represented?", False),
    ("wealth", "Community", "What can households afford?", False),
    ("resources", "Resource and supply", "Four resources, four separate screens", False),
    ("sun", "Resource / Sun", "Sun: strong resource, seasonal output", False),
    ("wind", "Resource / Wind", "Wind: the tower height matters", False),
    ("water", "Resource / Water", "Water: a proposed reach can still fail", False),
    ("biomass", "Resource / Biomass", "Biomass: verify fuel, not just tonnes", False),
    ("season", "Resource / Biomass season", "Biomass: the season constrains the plant", False),
    ("powerhouse", "Plant and site", "Locate the power house, then design the compound", False),
    ("dispatch", "Supply", "See how the plant serves the load", False),
    ("service", "Supply and reliability", "Energy balance is one part of service", False),
    ("risks", "Risks", "Turn uncertainty into checks and conditions", False),
    (
        "policy",
        "Policy and delivery",
        "Connect the study to real permissions and programmes",
        False,
    ),
    ("field", "Field plan", "What should the field team do first?", False),
    ("field-priority", "Field plan", "Ask the questions that can change the decision", False),
    ("context-annex", "Context evidence", "Annex 1 / Settlement change", True),
    ("context-annex-b", "Context evidence", "Annex 1 / People and vegetation", True),
    ("wealth-annex", "Context evidence", "Annex 1 / Wealth rank histograms", True),
    ("demand-annex", "Demand evidence", "Annex 2 / Demand cases and profiles", True),
    ("appliance-annex", "Demand evidence", "Annex 2 / Appliance and group evidence", True),
    ("productive-annex", "Productive-use evidence", "Annex 3 / Service business cases", True),
    (
        "productive-billing",
        "Productive-use evidence",
        "Annex 3 / Productive electricity and receipts",
        True,
    ),
    ("resource-annex", "Resource evidence", "Annex 4 / Candidate plots and exclusions", True),
    ("supply-annex", "Supply evidence", "Annex 4 / Monthly supply balance", True),
    ("access-annex", "Access evidence", "Annex 5 / Regional access and destinations", True),
    ("network-annex", "Network evidence", "Annex 6 / Circuit bill and feeder walk", True),
    ("network-options", "Network evidence", "Annex 6 / LV or MV and feeder evidence", True),
    ("finance-annex", "Finance evidence", "Annex 7 / Annual cash account", True),
    ("finance-stress-annex", "Finance evidence", "Annex 7 / Sensitivity and stress evidence", True),
    ("finance-ratios", "Finance evidence", "Annex 7 / Detailed-case financial ratios", True),
    ("risk-annex", "Risk evidence", "Annex 7 / Environmental and social screen", True),
    ("risk-register-1", "Risk evidence", "Annex 7 / Complete risk register", True),
    ("risk-register-7", "Risk evidence", "Annex 7 / Complete risk register", True),
    ("risk-register-13", "Risk evidence", "Annex 7 / Complete risk register", True),
    ("risk-register-19", "Risk evidence", "Annex 7 / Complete risk register", True),
    ("field-annex", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-annex-8", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-annex-15", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-annex-22", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-annex-29", "Field evidence", "Annex 8 / Complete field checklist", True),
    ("field-budget", "Field evidence", "Annex 8 / Budget, schedule and returns", True),
    ("portfolio-annex", "Report scope", "Annex 9 / Selection and portfolio boundary", True),
    ("passport", "Reproducibility", "Annex 9 / Run passport and local choices", True),
    ("sources-annex", "Reproducibility", "Annex 9 / Sources and dataset versions", True),
    ("sources-annex-13", "Reproducibility", "Annex 9 / Sources and dataset versions", True),
    ("sources-annex-25", "Reproducibility", "Annex 9 / Sources and dataset versions", True),
    ("step-versions", "Reproducibility", "Annex 9 / Engine and output versions", True),
    ("switches-0", "Reproducibility", "Annex 9 / Study options record", True),
    ("switches-19", "Reproducibility", "Annex 9 / Study options record", True),
    ("switches-38", "Reproducibility", "Annex 9 / Study options record", True),
    ("switches-57", "Reproducibility", "Annex 9 / Study options record", True),
    ("switches-76", "Reproducibility", "Annex 9 / Study options record", True),
    ("limits", "Evidence limits", "Annex 9 / Reconciliation and credits", True),
)


# ------------------------------------------------------------------ the pages, built
import re  # noqa: E402

EDITIONS = {"planner": PLANNER, "investor": INVESTOR}
MARK = "<!--v8-page:{}-->"
MARKED = re.compile(r"<!--v8-page:([\w-]+)-->")


def order(lens: str | None) -> tuple[tuple[str, str, str, bool], ...]:
    """The edition's pages in order; a lens with no edition of its own reads the planner's."""
    return EDITIONS.get(str(lens or ""), PLANNER)


def mark(key: str) -> str:
    """Where a v8 page starts inside a section's body: the content after it, up to the next
    mark, is that page's."""
    return MARK.format(key)


def split(body: list[str], first: str, known: frozenset[str] | None = None) -> dict[str, list[str]]:
    """A section's body cut into v8's pages at its marks; what comes before the first mark is
    the page `first`'s. A mark naming no page of v8 (`known`) moves nothing: its content stays
    on the page before it, never dropped."""
    pages: dict[str, list[str]] = {}
    key = first
    for part in body:
        pieces = MARKED.split(part)
        # [text, key, text, key, text, ...]
        if pieces[0]:
            pages.setdefault(key, []).append(pieces[0])
        for k, text in zip(pieces[1::2], pieces[2::2], strict=True):
            if known is None or k in known:
                key = k
            pages.setdefault(key, [])
            if text:
                pages[key].append(text)
    return pages


KEYS = frozenset(k for k, *_ in PLANNER)

# the report's own labels, and only those: a figure or table caption's bold label, and the label
# cell of the sources annex's list; a cited source's "Table 7" anywhere else is never touched
CAPTION = re.compile(r"<b>(Figure|Table) (\d+)\.</b>")
LABEL_CELL = re.compile(r"<td class=''>(Figure|Table) (\d+)</td>")


def numbering(parts: list[str]) -> dict[tuple[str, str], str]:
    """Each figure and table's new number, by its old one, in the parts' reading order."""
    seen: dict[tuple[str, str], str] = {}
    counts = {"Figure": 0, "Table": 0}
    for part in parts:
        for kind, n in CAPTION.findall(part):
            if (kind, n) not in seen:
                counts[kind] += 1
                seen[(kind, n)] = str(counts[kind])
    return seen


def renumber(parts: list[str]) -> list[str]:
    """Figures and tables numbered in the edition's reading order (v8): each caption's label
    and each label cell of the sources annex, nothing else on the page."""
    seen = numbering(parts)

    def caption(m: re.Match[str]) -> str:
        return f"<b>{m[1]} {seen.get((m[1], m[2]), m[2])}.</b>"

    def cell(m: re.Match[str]) -> str:
        return f"<td class=''>{m[1]} {seen.get((m[1], m[2]), m[2])}</td>"

    return [LABEL_CELL.sub(cell, CAPTION.sub(caption, part)) for part in parts]


# v8's parked rows: each a labelled reserved slot on its page, in v8's words, never left out and
# never "not supplied": its title, one plain sentence on what the page shows instead, and what it
# needs
PARKED: dict[str, tuple[str, str, str, str]] = {
    "appliances": (
        "P02",
        "Hourly load stacked by appliance",
        "Each group's daily energy by appliance is shown instead.",
        "Store each appliance's hourly contribution with its clock, season and household-group "
        "reconciliation. Hours per day alone cannot locate a load in time.",
    ),
    "productive": (
        "P03",
        "Productive-use suitability surface",
        "The found and proposed businesses are shown as places instead.",
        "Save a georeferenced per-activity score grid and its units or dimensionless scale; "
        "point proposals are not a continuous score surface.",
    ),
    "powerhouse": (
        "P05",
        "Power-house compound and equipment arrangement",
        "The chosen plot and the power house's place are shown instead.",
        "Save the fenced boundary, panel tables, spacing, azimuth, labelled buildings, battery "
        "and genset positions, maintenance access and source-specific works. No dimensions or "
        "orientation are guessed.",
    ),
    "service": (
        "P06",
        "Customer reliability under component failures",
        "The energy balance and the stored service shares are shown instead.",
        "Add failure and restoration evidence, protection design and customer-level service "
        "records before publishing outage-frequency or outage-duration promises.",
    ),
    "bankability": (
        "P07",
        "P90 cash flow and covenant resilience",
        "The central cash flow and its debt cover are shown instead.",
        "Store aligned cash-flow draws by year, including failed or unreachable cases and the "
        "financed debt schedule, before labelling a cash flow P90.",
    ),
    "demand-annex": (
        "P09",
        "Complete low and high system cases",
        "Demand at the offer for the cases the run stores is shown instead.",
        "Store each named case's own linked demand, sizing, network, costs and finance before "
        "comparing whole systems.",
    ),
    "access-annex": (
        "P10",
        "Named town, port and airport access maps",
        "The nearest town's distance is shown instead.",
        "Keep the town's saved geometry and distance on one map. Store sourced named port and "
        "airport destinations, coordinates and a road-route basis for their own maps.",
    ),
    "risk-annex": (
        "P11",
        "Flood, erosion, cyclone and other dated hazard overlays",
        "The risk register's stored screen is shown instead.",
        "Retain the usable dated hazard geometry, spatial resolution, licence and network "
        "intersection before drawing a full hazard map. A scalar risk row cannot recreate a "
        "hazard footprint.",
    ),
    "portfolio-annex": (
        "P12",
        "Portfolio report and programme allocation",
        "This report covers one study; the Portfolio pages hold the batch.",
        "Freeze a named cohort and a common tariff, engine, case, year, discount and service "
        "basis before drawing its maps, grant curve, budget allocation, concentration and "
        "inclusion charts.",
    ),
    "network-options": (
        "P14",
        "Alternative MV route and transformer map",
        "The options' stored comparison is shown instead.",
        "Store each evaluated option's own route and transformer positions before drawing the "
        "alternative next to the selected design.",
    ),
}


def parked(key: str) -> str:
    """A page's reserved slot, where the edition parks one: its title, what is shown instead, and
    what it needs; a slot a section already draws (`data-slot`) is drawn once."""
    if key not in PARKED:
        return ""
    sid, title, instead, need = PARKED[key]
    return (
        f"<div class='missing reserved' data-slot='{sid}'><b>{title}.</b> {instead} "
        f"It needs this: {need}</div>"
    )


# v8's titles that state one study's finding, in neutral words for every run: a run's own
# figures, not the title, say what its sun and its season hold
NEUTRAL_TITLES: dict[str, str] = {
    "sun": "Sun: the resource and its seasonal output",
    "season": "Biomass: what the season allows the plant",
}
