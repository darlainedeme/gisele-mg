// The solar year a run sized on, with its tag: PVGIS's service, version and dataset, measured, or
// NASA POWER's year by the Study options switch, proxy. Supply, the report's page and Compare all
// name it this way.
import type { SolarSource, Tag } from "../types";
import { TagChip } from "./Num";

type Rec = Record<string, unknown>;

/** The solar year a run's block 5 records, or for an older run its source, database and the version
 * its yield names, as the Compare API reads it. */
export function solarOf(b5: unknown): SolarSource | null {
  const res = ((b5 as Rec | undefined)?.resource ?? null) as Rec | null;
  if (!res) return null;
  const rec = res.solar_source as SolarSource | undefined;
  if (rec && rec.source) return rec;
  const src = res.source as string | undefined;
  if (!src) return null;
  const named = (((res.annual_kwh_per_kwp as Rec | undefined)?.sources as string[] | undefined) ?? [])[0];
  const version = named && named.includes("@") ? named.split("@")[1] : null;
  const dataset = (res.database as string | undefined) ?? null;
  const pvgis = src === "pvgis";
  return {
    source: pvgis ? "pvgis" : "nasa-power",
    label: version ? (pvgis ? `PVGIS ${version.split("-")[0]}, ${dataset}` : `NASA POWER, ${dataset}`) : src,
    version,
    dataset,
    tag: pvgis ? "measured" : "proxy",
  };
}

// the EU's sunshine service by the lexicon's reader name, its record in plain words
const SUNSHINE = "Hour-by-hour sunshine (EU)";

/** A solar record's dataset in plain words: SARAH3 is the satellite record, ERA5 the
 * reanalysis (the hover explains ERA5). */
export function recordWords(dataset: string | null | undefined): string | null {
  if (!dataset) return null;
  if (/SARAH/i.test(dataset)) return "satellite record";
  if (/ERA5/i.test(dataset)) return "ERA5 record";
  return null;
}

export function solarText(s: SolarSource | null | undefined): string {
  if (!s || !s.source) return "no solar year";
  if (s.source === "nasa-power") return `${s.label ?? "NASA POWER"}, ${SUNSHINE} gave none (Study options)`;
  const version = s.version ? s.version.split("-")[0] : null;
  const record = recordWords(s.dataset);
  return [version ? `${SUNSHINE} ${version}` : SUNSHINE, record].filter(Boolean).join(", ");
}

export function SolarLine({ s }: { s: SolarSource | null | undefined }) {
  return (
    <span className="solar-line">
      {solarText(s)} <TagChip tag={(s?.tag ?? null) as Tag | null} />
    </span>
  );
}
