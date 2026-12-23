// The biomass reading: on Site and resource's "Wind, hydro, biomass" tab, block 5's reading with the Study options
// switch "Biomass reading" (block5.biomass_option) on. Two fuels in the disk around the site: MapSPAM 2020's cereal
// residues for a gasifier genset and GLW4's cattle dung for a biogas genset, each as the resource, the fuel a year
// and the electricity it could make. MapSPAM's tonnes are CC BY-SA 4.0, so the panel carries their licence line.

import { MapspamLicence } from "../components/MapspamLicence";
import { TagChip } from "../components/Num";
import { Block, Callout, ScrollBox } from "../components/ui";
import { lookup } from "../lexicon";
import { at, type Rec } from "./common";

/** A dataset's id with its version ("glw4@2015-cattle-dvn-LHBICE-v1") by its reader name from
 * the lexicon ("Cattle map (2015)"), else the id as the run wrote it. */
export function datasetReaderName(id: string): string {
  return lookup(id.split("@")[0])?.reader || id;
}
import { ResidueCohorts } from "./residueSeason";

/** Block 5's biomass reading, or null when the switch was off (or the run is older). */
export function biomassOf(b5: unknown): Rec | null {
  const b = at(b5, "biomass");
  return b && typeof b === "object" ? (b as Rec) : null;
}

const n = (v: unknown, digits = 0): string =>
  Number(v ?? 0).toLocaleString("en-GB", { maximumFractionDigits: digits, minimumFractionDigits: digits });

// block 5's sentences name the crop and cattle datasets; a reader reads what each is (plain
// names). The sources line under the table and the licence keep the names.
const CROP_WORDS: [RegExp, string][] = [
  // the crop calendar's own id, and its name where a sentence leans on it
  [/\bggcmi-crop-calendar@\S+/gi, "the crop calendar"],
  [/\bits GGCMI maturity day\b/g, "its maturity day in the crop calendar"],
  [/\b(the|a|no) (rainfed |irrigated )?GGCMI(?: Phase ?3)? calendar\b/g, "$1 $2crop calendar"],
  [/\bwhole MapSPAM(?: \d{4})? production\b/g, "whole production in the crop map"],
  [/\bno GLW4 (cut|cells)\b/g, "no $1 of the livestock map"],
  [/\bGLW4(?: \d{4})?'s\b/g, "the livestock map's"],
  [/\bGLW4(?: \d{4})?/g, "the livestock map"],
  [/\bMapSPAM cells\b/g, "crop map cells"],
  [/\bMapSPAM(?: \d{4})?'s\b/g, "the crop map's"],
  [/\bMapSPAM(?: \d{4})?/g, "the crop map"],
  [/\bGGCMI(?: Phase ?3)?(?: crop)? calendar\b/g, "the crop calendar"],
  [/\bGGCMI(?: Phase ?3)?\b/g, "the crop calendar's"],
];

/** A sentence of block 5's biomass reading with each dataset by a plain description. */
export function cropWords(s: string): string {
  const t = CROP_WORDS.reduce((x, [re, to]) => x.replace(re, to), s);
  return t.replace(/([.!?]\s+)the (livestock map|crop map)/g, "$1The $2");
}

/** A fuel's electricity a year, in MWh, as the panel writes it. */
export function mwh(fuel: Rec): string {
  return `${n(Number(fuel.kwh_year ?? 0) / 1000, 1)} MWh/yr`;
}

/** The digits a fuel's resource shows with, so the resource times the fuel's own factor gives the
 * fuel a year as shown, to its last digit. The livestock map's density makes the head
 * count fractional: 20 head can stand for 20.115, and 20 x 36.5 is 730, not the 734.2 shown. */
export function resourceDigits(fuel: Rec): number {
  const res = Number(fuel.resource);
  const amount = Number(fuel.fuel_amount);
  const least = fuel.resource_unit === "head of cattle" ? 0 : 1;
  if (!(res > 0) || !Number.isFinite(amount)) return least;
  const per = amount / res;
  const shown = Math.round(amount * 10) / 10;
  for (let d = least; d <= 4; d++) {
    const r = Math.round(res * 10 ** d) / 10 ** d;
    if (Math.abs(Math.round(r * per * 10) / 10 - shown) < 1e-9) return d;
  }
  return 4;
}

// a figure and its unit on one line, what it counts under it
function Figure({ value, unit, what }: { value: string; unit: string; what?: string }) {
  return (
    <>
      {value} {unit}
      {what ? <div className="note">{what}</div> : null}
    </>
  );
}

function FuelRow({ fuel }: { fuel: Rec }) {
  const ok = fuel.available === true;
  const unit = String(fuel.resource_unit ?? "");
  const head = unit === "head of cattle";
  // "t/yr of cereals": the figure's unit, then what it counts
  const [resUnit, resWhat] = head ? ["head", "of cattle, a modelled count"] : unit.split(/ (?=of )/);
  const [fuelUnit, fuelWhat] = String(fuel.fuel_unit ?? "").split(/ (?=of )/);
  return (
    <>
      <tr data-fuel={String(fuel.fuel)} className={ok && fuel.formula ? "lead" : undefined}>
        <td>
          <b>{String(fuel.fuel)}</b>, for a {String(fuel.genset)}
          {!ok && <div className="note">{cropWords(String(fuel.note ?? ""))}</div>}
        </td>
        <td className="n">{ok ? <Figure value={n(fuel.resource, resourceDigits(fuel))} unit={resUnit} what={resWhat} /> : "none read"}</td>
        <td className="n">{ok ? <Figure value={n(fuel.fuel_amount, 1)} unit={fuelUnit} what={fuelWhat} /> : ""}</td>
        <td className="n">
          {ok ? mwh(fuel) : ""}
          {ok && <TagChip tag="proxy" />}
        </td>
      </tr>
      {/* the method on one line across the table, so the figures above read across */}
      {ok && fuel.formula ? (
        <tr className="follow method" data-method={String(fuel.fuel)}>
          <td colSpan={4} className="note">
            {String(fuel.formula)}
          </td>
        </tr>
      ) : null}
    </>
  );
}

/** How Supply reads the fuel: with the seasonal residue limit on, the residues by season and the
 * dung as a yearly total; off, as before. */
export function fuelLine(residues: Rec): string {
  return residues.season && typeof residues.season === "object"
    ? "the crop residues by season with the seasonal residue limit (the cohorts on Residues by season) and the dung as a yearly total."
    : "and the fuel is a yearly total, not yet limited by season.";
}

/** Biomass's fuels around the site, or (`season`) when each crop's residue is released and usable,
 * on Residues by season. */
export function BiomassReading({ b5, season = false }: { b5: unknown; season?: boolean }) {
  const r = biomassOf(b5);
  if (season) {
    const residues = ((r?.residues ?? {}) as Rec);
    return (
      <Block title="Residues by season">
        {residues.available === true ? (
          <>
            <ResidueCohorts season={residues.season} />
            <MapspamLicence />
          </>
        ) : (
          <div className="note" data-testid="residue-season-none">
            {r ? "No crop residue is read around this site, so there is no season to show." : "Biomass isn't read on this run, so there is no residue season to show."}
          </div>
        )}
      </Block>
    );
  }
  if (!r) {
    return (
      <Callout kind="info">
        Biomass isn't read on this run. "Biomass reading" in Study options reads the crop residues and the cattle dung around the site.
      </Callout>
    );
  }
  const residues = (r.residues ?? {}) as Rec;
  const biogas = (r.biogas ?? {}) as Rec;
  // a site whose country has no crop or cattle cut, or whose cut misses the disk, reads neither
  // fuel: say so rather than show an empty table
  if (residues.available !== true && biogas.available !== true) {
    return (
      <Callout kind="info">
        No crop or cattle data covers the area around this site, so biomass isn't read here and Supply sizes no gasifier or biogas genset.
      </Callout>
    );
  }
  const crops = Object.entries((residues.by_crop ?? {}) as Record<string, number>);
  const attributions = ((r.attributions as Rec[] | undefined) ?? []).filter((a) => a && typeof a === "object");
  // what the reading left out, by name: a crop with no ratio, bad cells
  const leftOut = [residues, biogas].flatMap((f) => ((f.not_evaluated as Rec[] | undefined) ?? []).filter((o) => o && typeof o === "object"));
  return (
    <Block
      title="Biomass around the site"
      how={
        <>
          MapSPAM 2020's cereal tonnes and GLW4's cattle in a disk of {n(r.radius_km, 1)} km around the outline's centre (the outline's
          equivalent radius plus 5 km), each gridded cell counted by its share inside the disk, as productive use reads its catchments.
          The residue ratios, the recoverable share, the gasifier's kilograms per kWh and the dung and biogas yields are placeholders until
          they are validated. A screening reading: Supply sizes a gasifier genset and a biogas genset on these years of fuel with this switch on,{" "}
          {fuelLine(residues)}{" "}
          {String(r.note ?? "")}
        </>
      }
    >
      {/* the table and its notes in one frame; the residues by season on their own sub-page */}
      <ScrollBox label="The biomass around the site">
        <div className="tw">
          <table className="t" data-testid="biomass-reading">
            <thead>
              <tr>
                <th>Fuel</th>
                <th className="n">In the disk</th>
                <th className="n">Fuel a year</th>
                <th className="n">Electricity</th>
              </tr>
            </thead>
            <tbody>
              <FuelRow fuel={residues} />
              <FuelRow fuel={biogas} />
            </tbody>
          </table>
        </div>
        {residues.available === true && crops.length > 0 && (
          <div className="note" data-testid="biomass-crops">
            Cereals in the disk: {crops.map(([k, v]) => `${k} ${n(v, 1)} t`).join(", ")}. Cassava isn't counted: its stems aren't a gasifier
            fuel.
          </div>
        )}
        {leftOut.length > 0 && (
          <div className="note" data-testid="biomass-not-evaluated">
            Not evaluated:{" "}
            {leftOut
              .map((o) => (o.crop ? `${String(o.crop)} (${cropWords(String(o.reason))})` : o.cells ? `${n(o.cells)} cells (${cropWords(String(o.reason))})` : cropWords(String(o.reason))))
              .join("; ")}
            .
          </div>
        )}
        {typeof residues.year_basis === "string" && (
          <div className="note" data-testid="biomass-basis">
            Over {residues.year_basis}. Residue is dry tonnes per tonne of reported product, with one recoverable share applied once; the
            season isn't evaluated here.
          </div>
        )}
        {typeof r.sampler === "string" && (
          <div className="note" data-testid="biomass-sampler">
            {r.sampler}.
          </div>
        )}
        <div className="note" data-testid="biomass-sources">
          {attributions.map((a) => `${datasetReaderName(String(a.dataset))}, ${String(a.licence)}`).join("; ")}
        </div>
        {residues.available === true && <MapspamLicence />}
      </ScrollBox>
    </Block>
  );
}
