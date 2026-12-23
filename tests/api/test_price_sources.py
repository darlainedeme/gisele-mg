"""Source dates decorate prices without changing computing inputs."""

import copy
import json

from gisele.api.price_sources import price_sources


def test_country_register_dates_keep_source_precision_and_missingness() -> None:
    moz = price_sources("MOZ", {})
    assert moz["diesel_usd_l"]["date"] == "2026-05-07"
    assert moz["utility_standard_usd_kwh"]["date"] == "2019-03"
    assert moz["utility_lifeline_usd_kwh"]["date"] == "2019-03"
    assert moz["block9.public_tariff_usd_kwh"]["date"] == "2019-03"
    assert moz["fx_per_usd"]["label"] == "2026-09-18 to 2026-09-22"
    assert moz["petrol_usd_l"]["date"] is None
    assert price_sources("RWA", {})["diesel_usd_l"]["date"] == "2026-06-06"
    assert all(s["date"] is None for s in price_sources("XXX", {}).values())


def test_user_edits_have_no_invented_date_and_params_stay_exactly_equal() -> None:
    params = {
        "assumptions": {
            "country.diesel_usd_l": 1.9,
            "country.utility_standard_local_kwh": 7,
            "block6.diesel_usd_l": {"value": 2, "measured": True},
            "block9.public_tariff_usd_kwh": 0.2,
        }
    }
    before = copy.deepcopy(params)
    dates = price_sources("MOZ", params)
    assert dates["diesel_usd_l"]["date"] is None
    assert dates["utility_standard_usd_kwh"]["date"] is None
    assert dates["block6.diesel_usd_l"]["date"] is None
    assert dates["block9.public_tariff_usd_kwh"]["date"] is None
    assert dates["fx_per_usd"]["date"] == "2026-09-22"
    assert params == before
    assert price_sources("MOZ", json.dumps(params)) == dates
