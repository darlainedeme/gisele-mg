"""Electric cooking as one selected case.

The connected households block 3 decides (a frozen cohort: the connection decision does not see
cooking) take part at an eligible share q and a take-up a, N_part = N_conn q a. Each participant
adds one case's daily energy e, never two cases summed:

- `epc_stacking`, the default case: H x 0.155 kWh a day, H the run's persons per household, Leach et
  al. 2019 Table 10 p. 44 (P), with no further half-menu factor;
- `full_electric_mixed`: 1.6 kWh a household-day (P, bounds 1 to 3 D), with no extra H;
- `measured_partial_use`: 0.3235 kWh a day, Umeme's 9.84 kWh a month (Avila 2025 Table 2,
  P), its exposure and active days already in it;
- `menu_events`: summed from admitted recipe records only. None is admitted, so the case
  reads "not evaluated", never zero.

Input-meter kWh already include the appliances' losses, so no efficiency divides them. The day's
energy follows a 24-hour template (`cooking_hourly_shares.csv`, D): 0.2 over 05:00 to 09:00, 0.3
over 10:00 to 14:00 and 0.5 over 17:00 to 21:00, evenly, on the local clock block 3's hourly year
runs on. It is an energy template, not an event-start law or a peak: E_t = E_day s_t and P_mean =
E_t / dt. The day repeats over the year (repeated daily intensity, not a redistributed annual
total).

The baseline's service levels take RAMP's appliance baskets, whose cooking component is not
separated, so the overlap with the new cooking is unresolved: the case is additional demand,
B + C_new, and the net increment is unknown (the method's rule for unknown overlap). Off
(`block3.ecooking`, the default), nothing here is added.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.params import Param
from gisele.core.types import Tag, Value

CASES = ("epc_stacking", "full_electric_mixed", "measured_partial_use", "menu_events")
# The three offer-labelled take-up presets, all D,
# sensitivities and not forecasts; Uganda, Kenya, Rwanda and Nigeria take the same set as a stated
# proxy (lines 9 to 20)
PRESETS: dict[str, tuple[float, str]] = {
    "cash_retail": (0.05, "5%, cash retail with no programme (D)"),
    "appliance_finance": (0.25, "25%, appliance finance with training (D)"),
    "subsidised_epc": (0.50, "50%, a free or subsidised EPC with training (D)"),
}
# block 3's parameters that exist only while cooking is on: kept out of its stored output
# otherwise, so a run that leaves the switch is the default's bytes
PARAM_KEYS = (
    "ecooking",
    "ecooking_case",
    "ecooking_takeup_preset",
    "ecooking_takeup",
    "ecooking_eligible_share",
    "ecooking_epc_kwh_person_day",
    "ecooking_full_electric_kwh_day",
    "ecooking_partial_use_kwh_day",
    "ecooking_device_kw",
)
ALLOWANCE_KEYS = ("ecooking_power_allowance",)
HOURS_PER_DAY = 24
DAYS = 365
TOLERANCE = 1e-12


def _template() -> np.ndarray:
    s = np.zeros(HOURS_PER_DAY)
    s[5:9] = 0.2 / 4  # 05:00 to 09:00
    s[10:14] = 0.3 / 4  # 10:00 to 14:00
    s[17:21] = 0.5 / 4  # 17:00 to 21:00
    return s


SHARES = _template()
TEMPLATE = "cooking_hourly_shares.csv, D"
METHOD = "one case, one cohort, signed replacement"
RULE = (
    "N_part = N_conn q a on the connected households block 3 decides (a frozen cohort); daily "
    "energy N_part e for the one selected case, never two summed; E_t = E_day s_t over a "
    "24-hour template on the local clock, the day repeated over the year; no efficiency division "
    "(input-meter kWh); the load the supply serves is B + C_new"
)
OVERLAP = (
    "unresolved: the baseline's service levels take RAMP's appliance baskets, whose cooking "
    "component is not separated, so the cooking is additional demand (B + C_new) and the "
    "net increment over today's household load is unknown"
)
FROZEN = (
    "the connection decision, kWh per connection, ARPU and the households' kWh quantiles stay "
    "the baseline service's: cooking does not enter the willingness to pay (a frozen cohort; "
    "an affordability rerun is a separate case)"
)
NETWORK = (
    "the LV network is designed on the baseline buildings' load: cooking's feeder load and each "
    "participant's service capability wait for a network method"
)
ALLOWANCE_RULE = (
    "a cooking allowance on top of the household's level: a participant keeps "
    "the service level the baseline chose, and its power limit becomes max(that level, the "
    "device's input power); the device's rating is a limit, never a constant cooking power"
)
ALLOWANCE_TERMS = (
    "an allowance the offer must grant, not a level households chose: who connects, at which "
    "level, and the willingness to pay stay the baseline's (the frozen cohort)"
)
ALLOWANCE_BILLING = (
    "the cooking energy is billed at the energy charge only, with no fixed fee (D): the "
    "bundle's bill_usd_month"
)
ALLOWANCE_FEEDER = (
    "not assessed: the feeder and the circuit each participant's cooker loads are not computed"
)
NETWORK_ALLOWANCE = (
    "the LV network is designed on the baseline buildings' load; the service capability is by "
    "allowance"
)
SOURCES = {
    "epc_stacking": "Leach et al. 2019, eCook modelling working paper, Table 10 p. 44",
    "full_electric_mixed": "full electric mixed menu, 1.6 kWh/day",
    "measured_partial_use": "Avila 2025, A2EI and Umeme EPC pilot, Table 2: 9.84 kWh a month",
    "menu_events": "admitted recipe records (none admitted)",
}
# published comparisons beside the result (C)
BENCHMARKS = (
    {
        "what": "residential mean, kWh/month",
        "range": "6 (East and Southern Africa) and 8.1 (West and Central Africa)",
        "source": "AMDA 2024 p. 51, Table 7",
        "note": "a basic-appliance service; cooking adds to it",
    },
    {
        "what": "cooking, kWh/day",
        "range": "0.3235 (Umeme partial use) to 1.40 (Kenya full electric)",
        "source": "Avila 2025 Table 2; Leach et al. 2019 Table 10",
        "note": "a half menu should fall between",
    },
    {
        "what": "cooking bill, USD/month",
        "range": "1.08 to 2.11 (UGX 4,100 to 7,900, as printed)",
        "source": "Avila 2025 Table 2, Umeme, cooking at the domestic tariff",
        "note": "",
    },
)


@dataclass(frozen=True)
class Case:
    """One selected case's daily energy per participant, or why it is not evaluated."""

    name: str
    kwh_day: float | None
    tag: Tag
    basis: str
    reason: str | None = None


EDITED = (Tag.USER, Tag.MEASURED)

# the stored P10, P50 and P90 rows: the baseline's draws, picked on the households' energy without
# cooking, each with its own cooking added
DRAWS = (
    "the P10, P50 and P90 hourly totals are the baseline's selected draws (picked on the "
    "households' energy without cooking), each with its own draw's cooking added: a "
    "baseline-selected scenario, not re-ranked on the total with cooking, so not a verified "
    "percentile of it"
)


def _input(params: Mapping[str, Param] | None, key: str, default_tag: Tag) -> tuple[Tag, str]:
    """An input's tag and, when the user edited it, its basis: an edit keeps its own U or M tag,
    never the default's P or D."""
    if params is None or key not in params:
        return default_tag, ""
    prm = params[key]
    if prm.tag in EDITED:
        return prm.tag, prm.basis
    return default_tag, ""


def _valid(x: float) -> bool:
    """A cooking energy, coefficient or household size the case may use: finite and not negative.
    Zero is a valid energy."""
    return math.isfinite(x) and x >= 0.0


def case_energy(
    name: str,
    persons: float | None,
    p: dict[str, Any],
    params: Mapping[str, Param] | None = None,
) -> Case:
    """The daily energy e of one participating household under the selected case. An
    operative input that is negative or not finite reads not evaluated, never a computed
    negative load."""
    if name not in CASES:
        raise ValueError(f"ecooking_case must be one of {', '.join(CASES)}")
    if name == "epc_stacking":
        coef = float(p["ecooking_epc_kwh_person_day"])
        tag, edited = _input(params, "ecooking_epc_kwh_person_day", Tag.PROXY)
        basis = f"H x {coef:g} kWh a person-day" + (f" ({edited})" if edited else "")
        if not _valid(coef):
            return Case(
                name,
                None,
                tag,
                basis,
                "the kWh a person-day must be finite and not negative: the case is not evaluated",
            )
        if persons is None or not math.isfinite(persons) or persons <= 0:
            return Case(
                name,
                None,
                Tag.DEFAULT,
                basis,
                "no persons per household for the site: the stacking case needs H",
            )
        return Case(name, persons * coef, tag, f"{basis}, H = {persons:g} persons per household")
    if name in ("full_electric_mixed", "measured_partial_use"):
        key = (
            "ecooking_full_electric_kwh_day"
            if name == "full_electric_mixed"
            else "ecooking_partial_use_kwh_day"
        )
        e = float(p[key])
        tag, edited = _input(params, key, Tag.PROXY)
        what = (
            "a household-day, no extra H"
            if name == "full_electric_mixed"
            else "a day, its exposure and active days in it"
        )
        basis = f"{e:g} kWh {what}" + (f" ({edited})" if edited else "")
        if not _valid(e):
            return Case(
                name,
                None,
                tag,
                basis,
                "the kWh a day must be finite and not negative: the case is not evaluated",
            )
        return Case(name, e, tag, basis)
    return Case(
        name,
        None,
        Tag.DEFAULT,
        "the matched recipe records' input electricity",
        "no recipe or batch record is admitted for the site: menu events are not evaluated",
    )


def takeup(p: dict[str, Any]) -> tuple[float, Tag, str]:
    """The take-up a: a preset's share, or the user's own (0 until entered)."""
    preset = str(p["ecooking_takeup_preset"])
    if preset in PRESETS:
        share, label = PRESETS[preset]
        return share, Tag.DEFAULT, f"preset {label}: a sensitivity, not a forecast"
    if preset != "none":
        raise ValueError(f"ecooking_takeup_preset must be none or one of {', '.join(PRESETS)}")
    a = float(p["ecooking_takeup"])
    if not 0.0 <= a <= 1.0:
        raise ValueError("ecooking_takeup must be between 0 and 1")
    return (
        a,
        Tag.USER if a else Tag.DEFAULT,
        ("the user's own share" if a else "no preset selected and no share entered: 0"),
    )


def participants(
    connected: np.ndarray | float, eligible: float, share: float, *, eligible_applied: bool = False
) -> np.ndarray:
    """N_part = N_conn q a; an incoming count already eligible takes no q again."""
    if not 0.0 <= eligible <= 1.0:
        raise ValueError("ecooking_eligible_share must be between 0 and 1")
    q = 1.0 if eligible_applied else eligible
    out: np.ndarray = np.asarray(connected, dtype=np.float64) * q * share
    return out


def year_shape(days: int = DAYS) -> np.ndarray:
    """kWh in each hour of the year for 1 kWh a day: the template, the day repeated."""
    out: np.ndarray = np.tile(SHARES, days)
    return out


def fits(kwh: float, device_kw: float, dt_h: float) -> bool:
    """An interval's energy within what the device's input power gives in it."""
    return kwh <= device_kw * dt_h + TOLERANCE


def feasible(kwh_day: float, device_kw: float) -> bool:
    """The template's busiest hour for one participant within the device's input power."""
    return fits(kwh_day * float(SHARES.max()), device_kw, 1.0)


def replace(
    baseline: np.ndarray, old: np.ndarray | None, new: np.ndarray
) -> tuple[np.ndarray, np.ndarray | None]:
    """The signed replacement on a matched cohort, meter and clock: L = B - C_old + C_new and
    delta = C_new - C_old, with 0 <= C_old <= B checked. An unknown C_old is not zero: the
    load is the additional case B + C_new and the delta is unknown (None)."""
    b = np.asarray(baseline, dtype=np.float64)
    n = np.asarray(new, dtype=np.float64)
    if n.shape != b.shape:
        raise ValueError("the cooking series and its baseline must share a clock")
    if old is None:
        return b + n, None
    o = np.asarray(old, dtype=np.float64)
    if o.shape != b.shape:
        raise ValueError("the old cooking series and its baseline must share a clock")
    if bool((o < -TOLERANCE).any()) or bool((o > b + TOLERANCE).any()):
        raise ValueError("the replaced cooking must lie within its baseline in every interval")
    return b - o + n, n - o


def _allowance(
    device_kw: float | None, device_tag: Tag, levels_w: tuple[float, ...], level_tag: Tag
) -> dict[str, Any]:
    """The option A: each of the offer's levels with the power limit a participant on it takes,
    max(level, device). A device power that is not finite or not above zero grants nothing."""
    base: dict[str, Any] = {
        "rule": ALLOWANCE_RULE,
        "terms": ALLOWANCE_TERMS,
        "billing": ALLOWANCE_BILLING,
        "feeder": ALLOWANCE_FEEDER,
        "sources": ["docs/methods/04-demand.md"],
    }
    if device_kw is None:
        return {
            "status": "not_granted",
            "reason": "the device's input power must be finite and above zero",
            **base,
        }
    device_w = device_kw * 1000.0
    return {
        "status": "granted",
        **base,
        "limits": [
            {
                "level_w": w,
                "limit": value(
                    max(w, device_w),
                    "W",
                    device_tag if device_w > w else level_tag,
                    "the device's input power, above the level"
                    if device_w > w
                    else "the level itself, at or above the device's power",
                ),
            }
            for w in levels_w
        ],
    }


def value(x: float, unit: str, tag: Tag, note: str) -> Value:
    return Value(value=round(float(x), 6), unit=unit, tag=tag, note=note)


ELIGIBLE_DEFAULT = "placeholder (D): every connected household eligible"
DEVICE_DEFAULT = "an EPC's input power (ws02.epc_input_power, 0.7 to 1.2 D)"


def record(
    case: Case,
    p: dict[str, Any],
    share: float,
    share_tag: Tag,
    share_basis: str,
    *,
    top_level_w: float,
    top_level_tag: Tag = Tag.DEFAULT,
    top_level_basis: str = "the offer's highest service level",
    params: Mapping[str, Param] | None = None,
    allowance: bool = False,
    levels_w: tuple[float, ...] = (),
) -> dict[str, Any]:
    """Block 3's `ecooking` record: the case, its rule, inputs and flags (site level). Each input
    keeps its own tag, an edit its U or M, and the offer's top service level carries the offer's
    provenance. With `allowance` each of the offer's levels `levels_w` takes the device's power as
    its limit when that is higher, and the capability reads assessed by allowance."""
    device_kw = float(p["ecooking_device_kw"])
    device_tag, device_edit = _input(params, "ecooking_device_kw", Tag.PROXY)
    q = float(p["ecooking_eligible_share"])
    q_tag, q_edit = _input(params, "ecooking_eligible_share", Tag.DEFAULT)
    q_note = (
        f"{q:.0%} of the connected households eligible: {q_edit}" if q_edit else ELIGIBLE_DEFAULT
    )
    device_ok = math.isfinite(device_kw) and device_kw > 0.0
    out: dict[str, Any] = {
        "status": "computed" if case.kwh_day is not None else "not_evaluated",
        "case": case.name,
        "case_basis": case.basis,
        "rule": RULE,
        "method": METHOD,
        "sources": [SOURCES[case.name]],
        "takeup": value(share, "share", share_tag, share_basis),
        "eligible_share": value(q, "share", q_tag, q_note),
        "template": {
            "shares": [round(float(s), 4) for s in SHARES],
            "basis": TEMPLATE,
            "note": "an energy template, not an event-start law or a peak",
        },
        "overlap": OVERLAP,
        "frozen_cohort": FROZEN,
        "network": NETWORK,
        "draws": DRAWS,
        "device": {
            "input_kw": value(
                device_kw,
                "kW",
                device_tag,
                f"{device_edit}; {DEVICE_DEFAULT}" if device_edit else DEVICE_DEFAULT,
            )
            if device_ok
            else Value(value=None, unit="kW", tag=device_tag, note=device_edit or DEVICE_DEFAULT),
            "top_service_level_w": top_level_w,
            "top_service_level": value(top_level_w, "W", top_level_tag, top_level_basis),
            "capability": (
                "not assessed: the device's input power must be finite and above zero"
                if not device_ok
                else f"not assessed: the offer's service levels top out at {top_level_w:g} W "
                f"against the device's {device_kw * 1000:g} W"
                if top_level_w < device_kw * 1000
                else "not assessed: the offer has a service level at the device's power"
            ),
        },
        "benchmarks": [dict(b, tag=Tag.REFERENCE.value) for b in BENCHMARKS],
    }
    if allowance:
        out["allowance"] = _allowance(
            device_kw if device_ok else None, device_tag, levels_w, top_level_tag
        )
        if device_ok:
            out["device"]["capability"] = (
                f"assessed: by allowance: each participant keeps its level and its power limit "
                f"is max(that level, the device's {device_kw * 1000:g} W), an allowance the "
                "offer must grant; the feeder and the circuit are not assessed"
            )
            out["network"] = NETWORK_ALLOWANCE
    if case.kwh_day is not None:
        out["kwh_participant_day"] = value(case.kwh_day, "kWh/day", case.tag, case.basis)
        if not device_ok:
            out["status"] = "not_evaluated"
            out["reason"] = (
                "the device's input power must be finite and above zero: the case is not evaluated"
            )
        elif not feasible(case.kwh_day, device_kw):
            out["status"] = "not_evaluated"
            out["reason"] = (
                f"the template's busiest hour asks {case.kwh_day * float(SHARES.max()):.3f} kWh "
                f"of one participant, more than the device's {device_kw:g} kW gives in an hour"
            )
    if case.reason:
        out["reason"] = case.reason
    return out
