"""Source-backed references and explicitly identified planning proxies.

These are pre-feasibility reservations, not a certification against any local code.
Source documents are linked, not redistributed. See METHODS.md for applicability.
"""

from dataclasses import asdict
from typing import Any

from .models import ModuleSpec, PowerHouseSpec, SiteAllowances, SpacingRules

SOURCES = {
    "aepc": {
        "title": "AEPC, Guidelines for the Feasibility Study of Solar Mini Grid Projects (2022)",
        "url": "https://aepc.gov.np/docs/guidelines-for-the-feasibility-study-of-solar-mini-grid-projects-1654685783.pdf",
        "location": "printed pp. 27 and 50, row-spacing trigonometry and fence setback",
    },
    "nabcep": {
        "title": "NABCEP PV Installer Resource Guide v5 (2011)",
        "url": "https://www.nabcep.org/wp-content/uploads/2011/10/Web-PV-Installer-Resource-Guide-10-17-11.pdf",
        "location": "pp. 19-21, six-hour solar window and Figure 20",
    },
    "pvsyst": {
        "title": "PVsyst, Sheds tilt optimization tool",
        "url": "https://www.pvsyst.com/help/project-design/orientations-in-v8/shed-optimization.html",
        "location": "limit-angle advice: 18 to about 22 degrees",
    },
    "gcr": {
        "title": "PVsyst, GCR",
        "url": "https://www.pvsyst.com/help/glossary/meteo-data/gcr-ground-coverage-ratio.html",
        "location": "collector area / pitch times row length; circulation areas excluded",
    },
    "roads": {
        "title": "Solomon Power, 2025 tender, Attachment D, Balance of Plant",
        "url": "https://www.ppa.org.fj/wp-content/uploads/2025/08/070825SP-SOLPOW-1135221-Section-6-Attachment-D-Balance-of-Plant.pdf",
        "location": "p. 6D-7: 4 m secondary roads, 6 m primary roads, project-specific 10 m APZ",
    },
    "fence": {
        "title": "BSES Yamuna, CEA safety provisions for solar installations",
        "url": "https://byplnetmtr.bsesdelhi.com/Key_CEA_Safety_Regulations.aspx",
        "location": "1.8 m minimum fence height; combined with AEPC height-based setback as a proxy",
    },
    "walkways": {
        "title": "PUB, Lower Seletar Reservoir floating PV draft EIA (2025)",
        "url": "https://www.pub.gov.sg/-/media/PUB/Public/WaterLoop/Sustainability/EIAFramework/LSR-FPV_DRAFT_EIA-Report_Final.pdf",
        "location": "section 2, 1.2 m row/perimeter walkways; adapted from floating PV, not a ground-mount rule",
    },
    "drainage": {
        "title": "GCS / Loci, Lotsane Solar hydrological assessment, 12 August 2024",
        "url": "https://www.enrcenergy.co.bw/uploads/4/2/1/5/4215011/hydrological_impact_assessment_report.pdf",
        "location": "conceptual stormwater channels; footprint proxy only, local hydraulics required",
    },
    "inverter": {
        "title": "SMA, Sunny Central CP XT transportation and installation requirements v7.2",
        "url": "https://files.sma.de/downloads/SCCPXT-TA-E7-en-72.pdf",
        "location": "2.562 m by 0.956 m footprint; directional manufacturer clearances must be checked",
    },
    "battery": {
        "title": "Sungrow PowerTitan product documentation",
        "url": "https://dl.sungrowpower.com/storageSystem/product/16/179.html",
        "location": "6.058 m by 2.438 m container footprint; geometric reference, not a battery capacity selection",
    },
    "ess_clearance": {
        "title": "ICC, IFC 2024, section 1207.8.3",
        "url": "https://www.iccsafe.org/wp-content/uploads/IFC-2024.pdf",
        "location": "10 ft (3.048 m) separation from listed exposures; uniform envelope is a planning proxy",
    },
    "gisele": {
        "title": "GISEle-L, block 5 siting defaults",
        "url": "https://github.com/darlainedeme/gisele-mg/blob/main/packages/core/src/gisele/core/block5/siting.py",
        "location": "8 m2/kWp, spacing 1.5, 60 m2 power house (explicit placeholder), growth margin separate",
    },
    "land_density": {
        "title": "Bolinger and Bolinger (2022), Land Requirements for Utility-Scale PV",
        "url": "https://emp.lbl.gov/publications/land-requirements-utility-scale-pv",
        "location": "empirical land-density trends; a benchmark, not a layout constraint",
    },
}

RULE_SOURCES = {
    "spacing.solar_window_half_hours": (
        "D",
        "nabcep",
        "3 hours either side of solar noon; mirrored for southern winter.",
    ),
    "spacing.max_shading_profile_angle_deg": (
        "P",
        "pvsyst",
        "20 degrees is the midpoint of the cited advice range, not a site-specific yield optimum.",
    ),
    "spacing.tilt_deg": (
        "P",
        "aepc",
        "Latitude-based tilt, with the explicitly configured minimum and a 60 degree cap; site/yield optimization still required.",
    ),
    "spacing.design_solar_elevation_deg": (
        "D",
        "nabcep",
        "None calculates winter-solstice elevation at the window edges, not clock time.",
    ),
    "spacing.track_width_m": (
        "P",
        "roads",
        "4 m secondary-road planning proxy, not all Solomon Power requirements.",
    ),
    "site.fence_setback_m": (
        "P",
        "fence",
        "1.8 m height reference paired with AEPC setback equal to fence height; applied on all sides.",
    ),
    "site.perimeter_road_width_m": (
        "P",
        "roads",
        "Secondary road width adopted for the perimeter reservation.",
    ),
    "site.drainage_width_m": (
        "D",
        "drainage",
        "2 m screening corridor is a placeholder. The source establishes drainage needs, not a universal width.",
    ),
    "site.block_walkway_width_m": (
        "P",
        "walkways",
        "1.2 m width transferred from floating PV as a planning proxy.",
    ),
    "site.block_span_m": (
        "D",
        None,
        "40 m block span is an exposed planning placeholder. No universal spacing interval was found.",
    ),
    "site.enabled": (
        "D",
        None,
        "Include explicit site reservations by default; false is comparison-only legacy mode.",
    ),
    "site.inverter.width_m": (
        "P",
        "inverter",
        "Reference product footprint, not electrical sizing.",
    ),
    "site.inverter.length_m": (
        "P",
        "inverter",
        "Reference product footprint, not electrical sizing.",
    ),
    "site.inverter.clearance_m": (
        "D",
        "inverter",
        "1 m uniform planning allowance; placeholder replacing directional product clearances.",
    ),
    "site.inverter.count": (
        "D",
        None,
        "One reference enclosure; user must set equipment count for the chosen electrical design.",
    ),
    "site.battery.width_m": (
        "P",
        "battery",
        "Reference container footprint; no storage capacity is inferred from PV kWp.",
    ),
    "site.battery.length_m": (
        "P",
        "battery",
        "Reference container footprint; no storage capacity is inferred from PV kWp.",
    ),
    "site.battery.clearance_m": (
        "P",
        "ess_clearance",
        "Uniform 3.048 m geometric envelope; jurisdiction, chemistry and test exceptions are not evaluated.",
    ),
    "site.battery.count": (
        "D",
        None,
        "One reference container; set zero if storage is not part of the site.",
    ),
    "power_house.width_m": (
        "P",
        "gisele",
        "10 by 6 m represents GISEle-L's 60 m2 placeholder, with separate external equipment reservations.",
    ),
    "power_house.length_m": (
        "P",
        "gisele",
        "The aspect ratio is a planning choice; this does not validate a 60 m2 building.",
    ),
}


def provenance(module, rules, house, site) -> dict:
    result = {}
    groups: dict[str, tuple[Any, Any]] = {
        "module": (module, ModuleSpec()),
        "spacing": (rules, SpacingRules()),
        "power_house": (house, PowerHouseSpec()),
        "site": (site, SiteAllowances()),
    }

    def visit(prefix, values, defaults):
        for name, value in values.items():
            key = prefix + "." + name
            if isinstance(value, dict):
                visit(key, value, defaults[name])
                continue
            tag, source, note = RULE_SOURCES.get(
                key, ("D", None, "Explicit planning input; no universal sourced default.")
            )
            result[key] = {
                "value": value,
                "default_value": defaults[name],
                "tag": "U" if value != defaults[name] else tag,
                "unit": "m"
                if name.endswith("_m")
                else "deg"
                if name.endswith("_deg")
                else "hours"
                if name.endswith("hours")
                else "kWp"
                if name.endswith("kwp")
                else None,
                "source_id": source,
                "note": note,
            }

    for prefix, (values, defaults) in groups.items():
        visit(prefix, asdict(values), asdict(defaults))
    return {
        "retrieved_on": "2026-11-16",
        "parameters": result,
        "sources": SOURCES,
        "tags": {
            "D": "planning default/placeholder",
            "P": "proxy adapted from cited reference",
            "U": "override of default",
        },
        "code_version": "pv-layout/0.2.0",
        "seed": None,
        "deterministic": True,
    }


def modern_provenance(module, rules, house, site, table, mini, sizing, battery_kwh, profile):
    """Record active inputs only, with owner defaults distinguished from references."""
    result = provenance(module, rules, house, site)
    result["code_version"] = "pv-layout/0.5.0"
    result["profile"] = profile
    result["sources"] = {
        **SOURCES,
        "owner": {
            "title": "Owner-requested compact mini-grid corrections, 2026-11-16",
            "url": "ROAD_SITING_PASS.md",
            "location": "Road-aligned compact fence, azimuth/loss comparison, adaptive whole tables and adjacent blocks, straight access, shared trenches and DEM drainage",
        },
        "byd_lvs": {
            "title": "BYD Battery-Box Premium LVS datasheet v1.0, 2024-06-26",
            "url": "https://www.bydbatterybox.com/uploads/downloads/BBOX_LVS_Datasheet_EN_V1.0_240626_L-668f94bd814fd.pdf",
            "location": "LVS 24.0: 24 usable kWh, 0.650 x 0.298 m floor footprint. Dimension proxy, not a large-bank compatibility specification.",
        },
        "sma_core1": {
            "title": "SMA Sunny Tripower CORE1 technical data, 2021",
            "url": "https://files.sma.de/downloads/STPCORE1-EN_210413_01.pdf",
            "location": "50 kW variant; 0.569 x 0.621 m footprint. Battery PCS uses the same dimensional placeholder, not this grid-following product.",
        },
    }
    params = result["parameters"]
    for key in list(params):
        if key.startswith(("site.inverter.", "site.battery.")) or key == "site.block_span_m":
            del params[key]
    for prefix, values in [("table", table), ("mini_grid", mini), ("house_sizing", sizing)]:
        for key, value in asdict(values).items():
            source = "owner" if prefix in ("table", "mini_grid") else None
            tag = "U" if source else "D"
            note = "Exposed planning input; owner-requested profile where specified. See METHODS.md for assumptions."
            if prefix == "house_sizing" and key.startswith("battery_cabinet_"):
                source, tag, note = (
                    "byd_lvs",
                    "P",
                    "Dimensions and usable capacity from a reference cabinet; compatibility is not inferred.",
                )
            if prefix == "house_sizing" and key in (
                "inverter_width_m",
                "inverter_depth_m",
                "inverter_unit_kw",
            ):
                source, tag, note = (
                    "sma_core1",
                    "P",
                    "PV enclosure reference; transferred to battery PCS as a dimensional proxy.",
                )
            if key in (
                "drainage_trigger_slope_pct",
                "drainage_width_m",
                "max_house_gate_distance_m",
                "cable_clearance_m",
                "tables_per_block",
                "rows_per_block",
            ):
                source, tag, note = (
                    None,
                    "D",
                    "Explicit planning placeholder; not a universal design standard.",
                )
            params[prefix + "." + key] = {
                "value": value,
                "tag": tag,
                "source_id": source,
                "unit": "m"
                if key.endswith("_m")
                else "kWh usable"
                if key.endswith("kwh")
                else "kW"
                if key.endswith("_kw")
                else "%"
                if key.endswith("pct")
                else "deg"
                if key.endswith("deg")
                else None,
                "note": note,
            }
    params["battery_usable_kwh"] = {
        "value": battery_kwh,
        "unit": "kWh usable",
        "tag": "U",
        "source_id": "owner",
        "note": "The run's own battery where it has one, else an explicit 2 kWh per target kWp planning assumption.",
    }
    for key in ("power_house.width_m", "power_house.length_m"):
        params[key].update(
            tag="D",
            source_id=None,
            note="Computed from rounded equipment counts, two battery banks, inverter banks and explicit service/wall allowances.",
        )
    return result
