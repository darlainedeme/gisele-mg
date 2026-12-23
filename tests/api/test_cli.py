from __future__ import annotations

import csv
from pathlib import Path

import pytest

from gisele.api.cli import build_parser, main


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "gisele" in capsys.readouterr().out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "serve" in capsys.readouterr().out


def test_serve_has_defaults() -> None:
    args = build_parser().parse_args(["serve"])
    assert args.host == "127.0.0.1"
    assert args.port == 8765


def _eligible_frame(path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "geohash",
                "village_name",
                "admin_cgaz_1",
                "num_buildings",
                "distance_to_existing_transmission_lines",
            )
        )
        for i in range(20):
            name = 'Test, "São"' if i == 0 else f"Location #{i}"
            writer.writerow((f"id-{i:02}", name, "A", 120, 10))


def test_batch_inclusion_cli_exports_every_site_and_defaults(tmp_path: Path) -> None:
    frame, output = tmp_path / "frame.csv", tmp_path / "probabilities.csv"
    _eligible_frame(frame)
    original = frame.read_bytes()
    command = ["batch", "inclusion-probabilities", str(frame), "--output", str(output)]
    args = build_parser().parse_args(command)
    assert (args.n, args.draws, args.seed) == (19, 1000, 0)
    assert main([*command, "--n", "1"]) == 0
    with output.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == ["site_id", "name", "probability", "draws"]
        rows = list(reader)
    assert len(rows) == 20
    assert rows[0] == {
        "site_id": "id-00",
        "name": 'Test, "São"',
        "probability": "1.0",
        "draws": "1000",
    }
    assert [row["site_id"] for row in rows] == [f"id-{i:02}" for i in range(20)]
    assert all(row["probability"] == "0.0" and row["draws"] == "1000" for row in rows[1:])
    assert main([*command, "--n", "1", "--draws", "7", "--seed", "23"]) == 0
    with output.open(newline="", encoding="utf-8") as stream:
        assert {row["draws"] for row in csv.DictReader(stream)} == {"7"}
    assert frame.read_bytes() == original


def test_batch_inclusion_cli_rejects_invalid_inputs_before_writing(tmp_path: Path) -> None:
    frame, output = tmp_path / "frame.csv", tmp_path / "probabilities.csv"
    _eligible_frame(frame)
    command = ["batch", "inclusion-probabilities", str(frame), "--output", str(output)]
    original = frame.read_bytes()
    assert main(["batch", "inclusion-probabilities", str(frame), "--output", str(frame)]) == 2
    assert frame.read_bytes() == original
    assert main([*command, "--draws", "0"]) == 2
    assert not output.exists()
    frame.write_text("geohash,village_name\nid-0,Test\n", encoding="utf-8")
    assert main(command) == 2
    assert not output.exists()


def test_homesteads_publish_lists_side_tables_already_written(
    tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:  # type: ignore[no-untyped-def]
    """The homesteads' catalogue entry goes out on his word, from the side tables `build` wrote,
    without a second national pass; nothing to publish without them."""
    import json

    from gisele.data import adapters, homesteads, storage
    from gisele.data.catalogue import Catalogue
    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = storage.LocalStore(root=tmp_path)
    monkeypatch.setattr(adapters, "public_store", lambda: store)
    assert main(["homesteads", "publish", "--country", "MOZ"]) == 1
    assert "run `gisele homesteads build` first" in capsys.readouterr().out
    root = f"precompute/MOZ/{PRECOMPUTE_VERSION}/homesteads-{homesteads.HOMESTEADS_VERSION}"
    body = {"households": 7414756, "dropped": 1598098, "calibration": {}}
    store.put_bytes(f"{root}/calibration.json", json.dumps(body).encode())
    assert main(["homesteads", "publish", "--country", "MOZ"]) == 0
    entry = Catalogue.load(store).current(homesteads.HOMESTEADS_ID, "MOZ")
    assert entry is not None and entry.version == homesteads.version()
    assert "7,414,756 households in homesteads" in str(entry.notes)
    assert entry.licence == "ODbL-1.0"


@pytest.mark.parametrize(
    ("command", "module"), [("minigrids", "minigrids"), ("grid-planned", "grid_planned")]
)
def test_namespaced_mirrors_never_touch_the_shared_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, module: str
) -> None:
    """The mini-grid list and the planned grid publish in their own namespaces only, so the shared
    index, which every run's dataset versions come from, stays as it was."""
    import importlib

    from gisele.api import jobs
    from gisele.data import storage
    from gisele.data.catalogue import Catalogue

    ns = importlib.import_module(f"gisele.data.{module}")
    entry = {
        "dataset_id": ns.DATASETS[0],
        "version": "v-test",
        "iso3": "KEN",
        "mode": "mirror",
        "uri": "s3://bucket/x.parquet",
        "format": "parquet",
        "licence": "CC0-1.0",
        "attribution": "test",
    }
    store = storage.LocalStore(root=tmp_path / "store")
    monkeypatch.setattr(storage, "public_store", lambda: store)
    monkeypatch.setattr(jobs, "execute", lambda name, payload: {"entries": [entry]})
    monkeypatch.setenv("GISELE_HOME", str(tmp_path / "home"))
    assert main(["mirror", command, "--iso3", "KEN"]) == 0
    assert Catalogue.load(store).entries == []
    assert [e.dataset_id for e in ns.load_catalogue(store).entries] == [entry["dataset_id"]]


@pytest.mark.parametrize("name", ["minigrids", "grid-planned"])
def test_the_namespaced_mirror_jobs_return_their_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The mirror job itself, not a stand-in: `gisele mirror minigrids --iso3 KEN` published Kenya's
    list and then failed on its own return, because the job never built the result it hands back, so
    the CLI's record and its publish step never ran."""
    from gisele.api import jobs
    from gisele.data import grid_planned, minigrids, storage
    from gisele.data.catalogue import CatalogueEntry

    module = {"minigrids": minigrids, "grid-planned": grid_planned}[name]
    entry = CatalogueEntry(
        dataset_id=module.DATASETS[0],
        version="v-test",
        iso3="KEN",
        mode="mirror",
        uri="s3://bucket/x.parquet",
        format="parquet",
        licence="CC0-1.0",
        attribution="test",
    )
    store = storage.LocalStore(root=tmp_path / "store")
    monkeypatch.setattr(storage, "public_store", lambda: store)
    monkeypatch.setattr(storage, "private_store", lambda: store)

    def run(public: object, private: object, iso3: str, log: object) -> list[CatalogueEntry]:
        log("built")  # type: ignore[operator]
        return [entry]

    monkeypatch.setattr(module, "run", run)
    result = jobs.execute("mirror", {"name": name, "iso3": "KEN"})
    assert [e["dataset_id"] for e in result["entries"]] == [entry.dataset_id]
    assert result["log"] == ["built"]


def test_the_ghsl_population_raster_and_series_have_their_own_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`ghsl-pop` named both the 100 m raster's job and the history series' mirror: the job built
    the raster and the CLI then published it to the history namespace, which refused it. The raster
    is `ghsl-pop-100m`, into the shared index; the series keeps `ghsl-pop`, into its own
    namespace."""
    from typing import Any

    from gisele.api import jobs
    from gisele.data import storage
    from gisele.data.catalogue import Catalogue
    from gisele.data.mirror import history, rasters

    entry = {
        "dataset_id": "ghsl-pop-100m",
        "version": "v-test",
        "iso3": "UGA",
        "mode": "mirror",
        "uri": "s3://bucket/x.tif",
        "format": "cog",
        "licence": "CC-BY-4.0",
        "attribution": "test",
    }
    store = storage.LocalStore(root=tmp_path / "store")
    monkeypatch.setattr(storage, "public_store", lambda: store)
    monkeypatch.setenv("GISELE_HOME", str(tmp_path / "home"))
    calls: list[tuple[str, str]] = []

    def raster(s: object, iso3: str, log: object) -> dict[str, Any]:
        calls.append(("raster", iso3))
        return {"entries": [entry]}

    def series(s: object, iso3: str, log: object, **kw: object) -> dict[str, Any]:
        calls.append(("series", iso3))
        return {"entries": []}

    monkeypatch.setattr(rasters, "mirror_ghsl_pop", raster)
    monkeypatch.setitem(history.JOBS, "ghsl-pop", series)
    assert main(["mirror", "run", "ghsl-pop-100m", "--country", "UGA"]) == 0
    assert [e.dataset_id for e in Catalogue.load(store).entries] == ["ghsl-pop-100m"]
    assert jobs.execute("mirror", {"name": "ghsl-pop", "iso3": "UGA"})["entries"] == []
    assert calls == [("raster", "UGA"), ("series", "UGA")]
