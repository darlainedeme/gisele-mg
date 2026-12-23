"""Session-wide pytest configuration."""

from __future__ import annotations

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """PVGIS and NASA POWER answer from a deterministic fake for the whole session, so a
    background fetch started by a module fixture never reaches the network. A test that
    needs the real services uses the `real_solar_apis` fixture (and the network marker)."""
    from gisele.data import resource
    from tests.fixtures.pvgis_fake import FakeSolarApis

    resource.SOLAR.http = FakeSolarApis()
    # the wind reading's hours from the same fake's `tmy`
    resource.WIND_POINT.http = FakeSolarApis()


@pytest.fixture
def real_solar_apis(monkeypatch: pytest.MonkeyPatch) -> None:
    from gisele.data import resource

    monkeypatch.setattr(resource.SOLAR, "http", resource.http_json)
