"""Electric cooking's coincident draw against the plant: a report that sizes nothing.

Block 6 sizes on hourly means, and block 3's cooking template is an hourly energy share, so a
busiest hour of 13 participants at 0.076 kWh each is a 1 kW mean while each cooker draws its full
rating while it runs. This check is a cooking-component screen against nameplate: the participants
times the device's input power times a coincidence share, the cookers alone, against block 6's
battery inverter-charger kW, the power the load sees after sunset, and against its firm nameplate
(PV counts for none at the evening meal). It is flagged on the Supply page when the draw exceeds the
inverter-charger. The other load at the same time, the battery's charge, the generators' fuel and
availability and the feeder and circuit are not assessed, so a draw within the nameplate is not a
service shown delivered. It sizes nothing until a sourced coincidence exists.

The coincidence share's default is 1, every participant's cooker at its rating at once: a
bound, not an estimate, since no sourced coincidence for cookers on a mini-grid exists yet.
Off (`block6.ecooking_draw_check`, the default) is the default's bytes.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from gisele.core.types import Tag, Value

PARAM_KEYS = ("ecooking_draw_check", "ecooking_coincidence")
TOLERANCE_KW = 1e-6
RULE = (
    "a cooking-component screen against nameplate: participants x the device's input power x a "
    "coincidence share, the cookers alone, against block 6's battery inverter-charger kW and its "
    "firm nameplate (the inverter-charger and the generators, new and kept, as the power floor "
    "counts it; PV counts for none at the evening meal)"
)
SCREEN = "the cooking component against the plant's nameplate"
NOT_ASSESSED = (
    "not assessed: the other load drawing at the same time (the plant's headroom), the "
    "battery's state of charge, the generators' fuel and availability, and the feeder and the "
    "circuit; a draw within the nameplate is not a service the plant is shown to deliver"
)
SIZES = (
    "nothing: a report beside the sizing, which stays on hourly means; it sizes once a sourced "
    "coincidence exists (a load ensemble or a feeder method, both to come)"
)
COINCIDENCE_DEFAULT = (
    "placeholder (D): 1, every participant's cooker at its rating at once, a bound and not an "
    "estimate; no sourced coincidence for cookers on a mini-grid exists yet"
)
PARTICIPANTS_NOTE = (
    "block 3's P50 participants at the plateau, before the adoption ramp (the check's worst "
    "year), times the share the connection cost cap keeps of the residential load"
)
SOURCE = "the electric cooking report (1 Nov 2026)"


def _v(x: float, unit: str, tag: Tag, note: str) -> Value:
    return Value(value=round(float(x), 3), unit=unit, tag=tag, note=note)


def check(
    cooking: Mapping[str, Any],
    *,
    coincidence: float,
    coincidence_tag: Tag = Tag.DEFAULT,
    coincidence_basis: str = "",
    inverter_kw: float,
    firm_kw: float,
) -> dict[str, Any]:
    """Block 6's `ecooking_draw` record. `cooking` is what the runner reads of block 3's cooking
    (`runner.ecooking_inputs`): its status, the participants and the device's input power,
    each with its tag."""
    out: dict[str, Any] = {
        "screen": SCREEN,
        "rule": RULE,
        "not_assessed": NOT_ASSESSED,
        "sizes": SIZES,
        "sources": [SOURCE],
    }
    if cooking.get("status") != "computed":
        reason = cooking.get("reason") or "block 3's cooking case is not evaluated"
        return {"status": "not_evaluated", "reason": str(reason), **out}
    if not (math.isfinite(coincidence) and 0.0 < coincidence <= 1.0):
        return {
            "status": "not_evaluated",
            "reason": "the coincidence share must lie above 0 and at most 1: the check is not run",
            **out,
        }
    n = float(cooking["participants"])
    device_kw = float(cooking["device_kw"])
    draw = n * device_kw * coincidence
    c_note = (
        f"{coincidence:g}: {coincidence_basis}"
        if coincidence_basis
        else COINCIDENCE_DEFAULT
        if coincidence == 1.0
        else f"{coincidence:g}, placeholder (D): no sourced coincidence for cookers exists yet"
    )
    worst = _worst(
        (Tag(str(cooking["participants_tag"])), Tag(str(cooking["device_tag"])), coincidence_tag)
    )
    if draw <= inverter_kw + TOLERANCE_KW:
        status, flag = "within", None
    elif draw <= firm_kw + TOLERANCE_KW:
        status = "above_inverter"
        flag = (
            f"the cookers' coincident draw alone, {draw:,.1f} kW, exceeds the battery "
            f"inverter-charger's {inverter_kw:,.1f} kW nameplate; it is within the firm "
            f"{firm_kw:,.1f} kW nameplate with the generators, the other load at the same time "
            "not counted"
        )
    else:
        status = "above_firm"
        flag = (
            f"the cookers' coincident draw alone, {draw:,.1f} kW, exceeds the battery "
            f"inverter-charger's {inverter_kw:,.1f} kW nameplate and the firm "
            f"{firm_kw:,.1f} kW nameplate with the generators"
        )
    return {
        "status": status,
        **out,
        "participants": _v(
            n,
            "households",
            Tag(str(cooking["participants_tag"])),
            str(cooking.get("participants_note") or PARTICIPANTS_NOTE),
        ),
        "device_kw": _v(
            device_kw, "kW", Tag(str(cooking["device_tag"])), str(cooking.get("device_note") or "")
        ),
        "coincidence": _v(coincidence, "share", coincidence_tag, c_note),
        "draw_kw": _v(
            draw,
            "kW",
            worst,
            "participants x device kW x coincidence: an instantaneous draw, not an hourly mean",
        ),
        "inverter_kw": _v(
            inverter_kw, "kW", Tag.DEFAULT, "block 6's battery inverter-charger nameplate, as sized"
        ),
        "firm_kw": _v(
            firm_kw,
            "kW",
            Tag.DEFAULT,
            "the nameplate of the battery inverter-charger and the generators, new and kept, as "
            "sized",
        ),
        "flag": flag,
    }


# a product's tag, block 6's order (`supply._worst`): a user's edit first, then a placeholder,
# then a proxy; measured only when every factor is
def _worst(tags: tuple[Tag, ...]) -> Tag:
    for t in (Tag.USER, Tag.DEFAULT, Tag.PROXY):
        if t in tags:
            return t
    return Tag.MEASURED
