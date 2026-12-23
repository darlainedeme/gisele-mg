"""Record one finished study of the invented village as the example the app and the tests read.

The village is built by `tests/fixtures/synthetic.py`: about 400 invented buildings around an
invented road grid, with invented land cover, terrain and census cells. No real place is recorded.
The guided tour replays these answers, and the web tests read them, so neither needs a server, a
key or a prepared data layer.

    uv run python scripts/record_example.py                    # writes packages/web/example/
    uv run python scripts/record_example.py --home /tmp/study  # keeps the study, to record again

Each answer is two files named after the request: `<key>.json` (address, status, type) and
`<key>.gz` (the body). `ids.json` holds the study's fixed ids. Solar data come from the same offline
stand-in the tests use. The sizing runs on a few representative days, so a figure in the example is
a figure of an example, not a finding.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "packages" / "web" / "example"
sys.path.insert(0, str(ROOT))

RUN, SITE = "r_20260101000000_0000e8a0", "s_00000000e8a0e8a0"
NAME = "Example village"
DIGEST = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
PARAMS = {
    "mgpy.representative_days": 4,
    "mgpy.reduced_year_days": 8,
    "mgpy.step_duration_years": 10,
}


def key_of(path: str) -> str:
    """The recording's file name for one GET address."""
    return hashlib.sha256(f"GET {path}".encode()).hexdigest()[:24]


def paths(run: str, site: str, blocks: list[str], client: Any) -> list[str]:
    """Every address the pages of one finished study ask for."""
    r = f"/api/runs/{run}"
    out = [
        "/api/config",
        "/api/graph",
        "/api/studies",
        "/api/runs",
        "/api/runs?status=done",
        "/api/batches",
        f"/api/sites/{site}",
        r,
    ]
    plain = ("history", "ledger", "ranks", "dre", "served-areas", "land-change")
    out += [f"{r}/{p}" for p in plain]
    out += [f"{r}/{p}" for p in ("site-context", "bankability", "community/facilities", "model3d")]
    out += [f"{r}/{p}" for p in ("productive", "productive/activities", "productive_cases")]
    out += [f"{r}/{p}" for p in ("minigrids", "grid-planned", "pv-siting", "fieldplan/uploads")]
    out += [f"{r}/bankability?dscr=1.5", f"{r}/bankability?dscr=0.5"]
    out += [f"{r}/demand/day?bundle=central", f"{r}/demand/years?bundle=central"]
    out += [f"{r}/demand/classes?year={y}" for y in (1, 5)]
    out += [f"{r}/demand/surface?year={y}&bundle=central" for y in (1, 5, 6)]
    out += [f"{r}/households/by-type?bundle=central&year={y}" for y in (1, 5)]
    out += [f"{r}/households?bundle=central&offset=0&year=1&sort=id&descending=false"]
    out += [f"{r}/download/block3", f"{r}/model3d/terrain.png", f"{r}/map-layers"]
    for lens in ("planner", "investor"):
        q = f"lens={lens}"
        options = client.get(f"{r}/network/alternatives?{q}").json().get("options") or []
        out += [f"{r}/network/alternatives?option={o['id']}&{q}" for o in options[:1]]
        out += [f"{r}/{p}?{q}" for p in ("assumptions", "layers", "model3d", "productive_cases")]
        out += [f"{r}/{p}?{q}" for p in ("risks", "network/alternatives", "network/motors")]
        out += [f"{r}/fieldplan?days=5&team=4&meeting=true&{q}", f"{r}/report.html?{q}"]
        out += [f"{r}/grid-corridor?band_km=2&{q}"]
        out += [f"{r}/blocks/block9@{lens}/table/annual"]
        mgpy = f"{r}/blocks/block6_mgpy@{lens}"
        out += [f"{mgpy}/file/verdict_block{n}.json" for n in (6, 8, 9)]
        out += [f"{mgpy}/table/verdict_block9_annual"]
    for block in blocks:
        out += [f"{r}/blocks/{block}", f"{r}/blocks/{block}/index"]
        index = client.get(f"{r}/blocks/{block}/index")
        names = index.json().get("layers") or [] if index.status_code == 200 else []
        out += [f"{r}/layers/{block}/{n}" for n in names]
    return list(dict.fromkeys(out))


def study(home: Path) -> tuple[Any, str, str, str]:
    """The invented village's finished study in `home`: the client, its run, site and status."""
    import tests.conftest as setup

    setup.pytest_configure(None)  # the offline solar stand-in, as in the tests
    from fastapi.testclient import TestClient
    from tests.fixtures import golden, synthetic
    from tests.fixtures.runs import wait_finished

    from gisele.api.app import create_app
    from gisele.data.adapters import MEMO

    MEMO.clear()
    kept = home / "study.json"
    ctx = synthetic.build(home / "data")
    client = TestClient(create_app(profile="test", ctx=ctx, home=home / "home", skip=()))
    if kept.exists():
        run, site, status = json.loads(kept.read_text())
        return client, run, site, status
    site = golden.new_site(client, NAME)
    made = client.post("/api/runs", json={"site_id": site, "params": {"assumptions": PARAMS}})
    run = made.json()["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    status = wait_finished(orch, run)["status"]
    kept.write_text(json.dumps([run, site, status]))
    return client, run, site, status


def record(home: Path, out: Path) -> None:
    client, run, site, status = study(home)
    blocks = [b["block"] for b in client.get(f"/api/runs/{run}").json()["blocks"]]

    def fixed(text: str) -> str:
        """The fixed ids and folder, and each long digest by its first 16 digits: a whole one has
        the shape of a storage secret (scripts/check_secrets.py)."""
        text = text.replace(run, RUN).replace(site, SITE).replace(str(home), "/tmp/example")
        return DIGEST.sub(lambda m: m.group()[:16], text)

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    counts: dict[int, int] = {}
    for path in paths(run, site, blocks, client):
        got = client.get(path)
        kind = got.headers.get("content-type", "application/json").split(";")[0]
        body = got.content
        if kind.startswith(("application/json", "application/geo+json", "text/")):
            body = fixed(got.text).encode()
        where = fixed(path)
        meta = {"url": where, "status": got.status_code, "type": kind}
        (out / f"{key_of(where)}.json").write_text(json.dumps(meta, indent=1) + "\n")
        (out / f"{key_of(where)}.gz").write_bytes(gzip.compress(body, mtime=0))
        counts[got.status_code] = counts.get(got.status_code, 0) + 1
        if got.status_code != 200:
            print(got.status_code, where)
    ids = {"run": RUN, "site": SITE, "name": NAME, "status": status}
    (out / "ids.json").write_text(json.dumps(ids, indent=1) + "\n")
    print(f"{status}: {sum(counts.values())} answers recorded, by status {counts}")


if __name__ == "__main__":
    ask = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ask.add_argument("--out", type=Path, default=OUT)
    ask.add_argument("--home", type=Path, default=None)
    args = ask.parse_args()
    record(args.home or Path(tempfile.mkdtemp()), args.out)
    sys.stdout.flush()
    os._exit(0)  # the app's worker threads do not end by themselves
