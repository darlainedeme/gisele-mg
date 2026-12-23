"""Mirror geoBoundaries' gbOpen admin 1 to 3 for the named countries into the public bucket's
boundaries namespace (`gisele.data.boundaries`).

Runs where it is started.

    uv run python scripts/boundaries_mirror.py --iso3 MOZ KEN NGA RWA UGA
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

from gisele.data import boundaries as gb
from gisele.data.storage import public_store


def _client() -> Any:
    import httpx

    return httpx.Client(
        timeout=120.0,
        follow_redirects=True,
        headers={"User-Agent": "GISEle-L (+https://github.com/darlainedeme/gisele-mg)"},
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--iso3", nargs="+", default=["MOZ"])
    args = ap.parse_args()
    store = public_store()
    if store is None:
        raise SystemExit("needs the public store (R2_* variables)")
    client = _client()

    def get(url: str) -> Any:
        # geoBoundaries' site resets connections now and then (two of ten calls); ask again on a
        # dropped connection only, three times with backoff
        import httpx

        for attempt in range(3):
            try:
                return client.get(url)
            except httpx.TransportError:
                if attempt == 2:
                    raise
                time.sleep(10.0 * (attempt + 1))
        raise RuntimeError("unreachable")

    def get_json(url: str) -> Any:
        r = get(url)
        if r.status_code == 404:
            raise gb.Missing(f"{url} answered 404")
        r.raise_for_status()
        return r.json()

    def get_bytes(url: str) -> bytes:
        r = get(url)
        r.raise_for_status()
        return bytes(r.content)

    for iso3 in args.iso3:
        entry = gb.run(store, iso3, get_json, get_bytes)
        print(
            json.dumps(
                {
                    "iso3": iso3,
                    "version": entry.version,
                    "bytes": entry.size_bytes,
                    "levels": [
                        {k: lv[k] for k in ("level", "units", "licence", "commit")}
                        for lv in entry.extra["levels"]
                    ],
                    "missing": entry.extra["missing"],
                }
            )
        )


if __name__ == "__main__":
    main()
