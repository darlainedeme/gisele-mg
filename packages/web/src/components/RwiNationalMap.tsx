// Wealth's national map of the relative wealth index, read once a country and kept for the session
// (the route's answer is the country's, the same for every study in it). The figure is
// RwiMapFigure.tsx. While the answer comes, one line says so; where no national table is built, or
// the answer cannot be read, one line says that, and the rest of the tab is untouched.

import { useEffect, useState } from "react";
import { api } from "../api";
import type { RwiMapResponse } from "../rwiMap";
import { RwiMapFigure } from "./RwiMapFigure";

const asked = new Map<string, Promise<RwiMapResponse | null>>();

function read(iso3: string): Promise<RwiMapResponse | null> {
  let got = asked.get(iso3);
  if (!got) {
    got = api.rwiMap(iso3).catch(() => {
      // not kept: a later visit asks again
      asked.delete(iso3);
      return null;
    });
    asked.set(iso3, got);
  }
  return got;
}

export function RwiNationalMap({ iso3, centre, country }: { iso3: string | null | undefined; centre: { lon: number; lat: number } | null; country: string | null }) {
  const [map, setMap] = useState<RwiMapResponse | null | undefined>(undefined);
  useEffect(() => {
    if (!iso3) return;
    let live = true;
    setMap(undefined);
    void read(iso3).then((m) => {
      if (live) setMap(m);
    });
    return () => {
      live = false;
    };
  }, [iso3]);
  if (!iso3) return null;
  if (map === undefined) return <p className="note" data-testid="rwi-map-wait">Reading the country's settlements for the national wealth map.</p>;
  if (map === null) return <p className="note" data-testid="rwi-map-none">The national wealth map could not be read just now.</p>;
  if (map.status !== "computed" || !map.count)
    return <p className="note" data-testid="rwi-map-none">No national wealth map is built for {country ?? "this country"} yet.</p>;
  return <RwiMapFigure map={map} centre={centre} country={country} />;
}
