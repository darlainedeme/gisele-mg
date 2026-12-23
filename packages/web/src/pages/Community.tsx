import { CensusCheck } from "./censusCheck";
import { OnMap } from "../map/onMap";
import { TwinEditor } from "./TwinEditor";
import { WhatAHomesteadIs } from "./homesteadDiagram";
import { HouseholdRuleBlock, HouseholdWarning } from "./householdRule";
import { Fragment, useEffect, useMemo, useState } from "react";
import { GeoJsonLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { Num, TagChip, fmt } from "../components/Num";
import { BarsH } from "../components/charts";
import { AllOutputs, Block, Headline, InFull, KV, PageHead, Parts, Tile } from "../components/ui";
import { siteLayer } from "../map/MapView";
import { communityAnswer } from "../answers";
import type { PageProps } from "../App";
import type { Override, Tag as TagName, Twin, Value } from "../types";
import { readerText } from "../readerMode";
import { BlockWait } from "./common";
import { institutionLabel } from "./institutions";
import { NearestOutside, ratioOf, useCommunityFacilities } from "./communityFacilities";
import { CLASS, ClassLegend, OI, SUBTYPES } from "./legends";

const CLASS_VAR: Record<string, string> = {
  residential: "--res",
  commercial: "--com",
  public: "--pub",
  industrial: "--oi-sky",
  ancillary: "--anc",
  other: "--ink-3",
};

type Props = Record<string, unknown>;

export function CommunityPage(props: PageProps) {
  return props.tab === "edit-the-twin" ? <TwinEditor {...props} /> : <CommunityBody {...props} />;
}

function CommunityBody({ study, setMap, tab, go }: PageProps) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const twin = study.blocks.block2;
  const L = study.layers;
  // the run's people per facility and nearest facilities outside, on Public facilities
  const facilityAnswer = useCommunityFacilities(study.runId, on("public-facilities"));
  const [selected, setSelected] = useState<string | null>(null);
  // the survey sections show on their own sub-page; on the others they are offered off (the
  // census sections off every map but Field plan and the report)
  const [show, setShow] = useState({ sections: tab === "survey-sections", roads: true, lines: true, points: true, homesteads: true });
  useEffect(() => {
    setShow((s) => ({ ...s, sections: tab === "survey-sections" }));
    // a building picked on one sub-page stayed picked, its panel open, on the next: the pick and
    // its panel close when the sub-page changes
    setSelected(null);
  }, [tab]);

  const buildings = L["block2/buildings"];
  const byId = useMemo(() => {
    const m = new Map<string, Props>();
    buildings?.features.forEach((f) => m.set(String(f.properties.id), f.properties));
    return m;
  }, [buildings]);
  const overrides = study.status?.run.params.overrides ?? {};
  // clicking a building shows its homestead: every building of it outlined
  const selHome = selected ? String(byId.get(selected)?.homestead ?? "") : "";

  const layers = useMemo(
    () => [
      ...siteLayer(study.site?.geometry ?? null),
      ...(show.sections && L["block2/sections"]
        ? [
            new GeoJsonLayer({
              id: "sections",
              data: L["block2/sections"],
              filled: true,
              stroked: true,
              getFillColor: (f: GeoJSON.Feature) =>
                Number((f.properties as Props).section) % 2 ? [...OI.blue, 16] as [number, number, number, number] : [...OI.blue, 4] as [number, number, number, number],
              getLineColor: [...OI.blue, 170] as [number, number, number, number],
              getLineWidth: 1.5,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...(show.roads && L["block2/roads"]
        ? [
            new GeoJsonLayer({
              id: "roads",
              data: L["block2/roads"],
              stroked: true,
              getLineColor: [120, 120, 120, 200],
              getLineWidth: 1.5,
              lineWidthUnits: "pixels",
            }),
          ]
        : []),
      ...(buildings
        ? [
            new GeoJsonLayer({
              id: "buildings",
              data: buildings,
              filled: true,
              stroked: true,
              getFillColor: (f: GeoJSON.Feature) => {
                const p = f.properties as Props;
                return [...(CLASS[String(p.class)] ?? CLASS.other), 230] as [number, number, number, number];
              },
              getLineColor: (f: GeoJSON.Feature) => {
                const p = f.properties as Props;
                if (String(p.id) === selected) return [...OI.vermillion, 255] as [number, number, number, number];
                if (selHome && String(p.homestead ?? "") === selHome) return [...OI.green, 255] as [number, number, number, number];
                return p.lit ? ([...OI.orange, 255] as [number, number, number, number]) : [60, 60, 60, 70];
              },
              getLineWidth: (f: GeoJSON.Feature) => {
                const p = f.properties as Props;
                if (String(p.id) === selected) return 3;
                if (selHome && String(p.homestead ?? "") === selHome) return 2.5;
                return p.lit ? 2 : 0.5;
              },
              lineWidthUnits: "pixels",
              pickable: true,
              autoHighlight: true,
              highlightColor: [230, 159, 0, 120],
              onClick: (info: PickingInfo) => {
                const p = (info.object as GeoJSON.Feature | undefined)?.properties as Props | undefined;
                if (p) setSelected(String(p.id));
              },
              updateTriggers: { getLineColor: [selected, selHome], getLineWidth: [selected, selHome] },
            }),
          ]
        : []),
      // each homestead's buildings outlined together, and its one meter
      ...(show.homesteads && L["block2/homesteads"]
        ? [
            new GeoJsonLayer({
              id: "homesteads",
              data: L["block2/homesteads"],
              filled: false,
              stroked: true,
              getLineColor: (f: GeoJSON.Feature) =>
                (f.properties as Props).dropped
                  ? ([120, 120, 120, 160] as [number, number, number, number])
                  : ([...OI.green, 200] as [number, number, number, number]),
              getLineWidth: 1.5,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      // each institutional compound outlined: a school, a health unit or a similar institution with
      // the buildings that belong to it, one customer, no household
      ...(show.homesteads && L["block2/institutions"]
        ? [
            new GeoJsonLayer({
              id: "institutions",
              data: L["block2/institutions"],
              filled: false,
              stroked: true,
              getLineColor: [...OI.purple, 230] as [number, number, number, number],
              getLineWidth: 2.5,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...(show.homesteads && L["block2/meters"]
        ? [
            new GeoJsonLayer({
              id: "meters",
              data: L["block2/meters"],
              pointType: "circle",
              filled: true,
              stroked: true,
              getPointRadius: 3,
              pointRadiusUnits: "pixels",
              getFillColor: [30, 30, 30, 230],
              getLineColor: [255, 255, 255, 230],
              getLineWidth: 1,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...(show.lines && L["block2/existing_lines"]
        ? [
            new GeoJsonLayer({
              id: "existing-lines",
              data: L["block2/existing_lines"],
              stroked: true,
              filled: true,
              getLineColor: [...OI.vermillion, 230] as [number, number, number, number],
              getLineWidth: 2.5,
              lineWidthUnits: "pixels",
              pointType: "circle",
              getPointRadius: 5,
              pointRadiusUnits: "pixels",
              getFillColor: [255, 255, 255, 255],
              pickable: true,
            }),
          ]
        : []),
      ...(show.points
        ? (["facilities", "water_points"] as const)
            .filter((n) => L[`block2/${n}`])
            .map(
              (n) =>
                new GeoJsonLayer({
                  id: n,
                  data: L[`block2/${n}`],
                  pointType: "circle",
                  filled: true,
                  stroked: true,
                  getPointRadius: 6,
                  pointRadiusUnits: "pixels",
                  getFillColor: (n === "water_points" ? [...OI.sky, 255] : [...OI.purple, 255]) as [number, number, number, number],
                  getLineColor: [255, 255, 255, 255],
                  getLineWidth: 1.5,
                  lineWidthUnits: "pixels",
                  pickable: true,
                }),
            )
        : []),
    ],
    [study.site, L, buildings, selected, selHome, show],
  );

  const counts = twin?.summary.by_class ?? {};
  useEffect(() => {
    setMap({
      layers,
      showTiles: false,
      legend: <ClassLegend counts={counts} sections={show.sections && Boolean(L["block2/sections"])} />,
      tooltip: (info: PickingInfo) => {
        const p = (info.object as GeoJSON.Feature | undefined)?.properties as Props | undefined;
        if (!p) return null;
        switch (info.layer?.id) {
          case "homesteads":
            return `Homestead of ${p.buildings} buildings · ${p.households} household${Number(p.households) === 1 ? "" : "s"}${p.dropped ? " · dropped by the calibration to the census" : ""}`;
          case "institutions":
            return `${institutionLabel(String(p.kind))} with ${p.buildings} building${Number(p.buildings) === 1 ? "" : "s"} here · one customer, no household`;
          case "meters":
            return `The homestead's meter: ${p.households} household on this building, the one nearest a road`;
          case "buildings":
            return `${p.class}/${p.subtype} · ${p.households} households · ${Math.round(Number(p.area_m2))} m²${p.homestead_role ? ` · homestead ${p.homestead_role}${p.meter ? ", its meter" : ""}` : ""}${p.institution ? ` · ${p.institution_role === "seed" ? "the customer of" : "part of"} ${institutionLabel(String(p.institution_kind)).replace(/^An? /, "the ")}'s compound` : ""}${p.lit ? " · lit" : ""}${p.class_source ? ` · ${p.facility_name ?? p.subtype}, from ${officialList(p.class_source)}${p.classrooms ? `, ${p.classrooms} classrooms` : ""}${p.facility_class ? `, ${p.facility_class}` : ""}` : ""}`;
          case "sections":
            return `Section ${Number(p.section) + 1}: ${p.buildings} buildings, ${p.households} households`;
          case "existing-lines":
            return `${p.class ?? "power"}${p.voltage ? ` · ${p.voltage}` : ""}${p.name ? ` · ${p.name}` : ""}`;
          default:
            return `${p.name ?? p.category ?? info.layer?.id}`;
        }
      },
    });
    // counts changes with the twin
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layers, setMap, twin]);

  if (!twin) {
    return (
      <>
        <PageHead page="community" n={3} title="Community" question="What is here, building by building?" />
        <BlockWait study={study} block="block2" what="The digital twin" />
      </>
    );
  }
  const s = twin.summary;
  const sel = selected ? byId.get(selected) : undefined;
  const sheet = study.blocks.block1;
  const ratioInd = sheet?.indicators.find((i) => i.key === "people.gridded_over_twin");
  const ratio = typeof ratioInd?.value.value === "number" ? ratioInd.value.value : null;
  const wp = sheet?.indicators.find((i) => i.key === "people.population_worldpop")?.value.value;
  const twinPop = sheet?.indicators.find((i) => i.key === "people.population")?.value.value;
  const sections = (L["block2/sections"]?.features ?? []).map((f) => ({
    n: Number(f.properties.section) + 1,
    buildings: Number(f.properties.buildings),
    households: Number(f.properties.households),
  }));
  const total = Number(s.buildings.value ?? 0);
  const hh = Number(s.households.value ?? 0);
  const householdRule = twin.household_rule;

  return (
    <>
      <PageHead page="community" n={3} title="Community" question="What is here, building by building?" />
      {/* how households are counted, its warning and the rule to choose, here beside the homesteads
         they count (Baseline, which keeps the count) */}
      {on("homesteads-and-households") && <HouseholdWarning rule={householdRule} />}
      {/* what the green outlines are, with a diagram and its key */}
      {on("homesteads-and-households") && <WhatAHomesteadIs />}
      {on("buildings-by-type") && (
        <Headline
          tiles={
            <>
              <Tile label="buildings" v={s.buildings} />
              <Tile label="people" v={s.persons} digits={0} />
            </>
          }
        >
          {communityAnswer(twin)}
        </Headline>
      )}
      {on("homesteads-and-households") && (
        <CensusCheck
          worldpop={Number(wp ?? 0)}
          twinPeople={Number(twinPop ?? 0)}
          twinHouseholds={hh}
          ratio={ratio}
          onBaseline={() => go("demand", "baseline")}
        />
      )}
      {on("homesteads-and-households") && (
        <div className="tiles">
          <Tile label="Lit at night" v={s.lit_share} />
          <Tile label="Excluded as served" v={s.served_buildings} />
        </div>
      )}
      {on("homesteads-and-households") && <HouseholdRuleBlock study={study} rule={householdRule} />}
      {/* Buildings by type in two parts: the types and the map, then how each was classified, which
         joined it, so each part fits one screen */}
      {on("buildings-by-type") && (
        <Parts
          key="buildings-by-type"
          label="Parts of Buildings by type"
          parts={[
            {
              id: "by-type",
              title: "By type",
              body: (
                <>
      <Block title="Buildings by type">
        <BuildingClassification twin={twin} />
        <BarsH
          rows={Object.entries(s.by_subtype)
            .sort((a, b) => b[1] - a[1])
            .map(([k, n]) => ({ label: k.replace("/", " / "), value: n, color: `var(${CLASS_VAR[k.split("/")[0]] ?? "--ink-3"})` }))}
          total={total}
        />
      </Block>
      <Block title="On the map">
        {/* the layers' toggles on the map, not in the card */}
        <OnMap title="Buildings and the village">
          <div className="chips">
            {(Object.keys(show) as (keyof typeof show)[]).map((k) => (
              <label key={k} className="chip">
                <input type="checkbox" checked={show[k]} onChange={(e) => setShow({ ...show, [k]: e.target.checked })} />
                {k === "points" ? "facilities and water" : k === "lines" ? "existing lines" : k === "homesteads" ? "homesteads, institutions and meters" : k === "sections" ? "survey sections" : k}
              </label>
            ))}
          </div>
        </OnMap>
        <div className="note">
          {sel ? "" : "Click a building to see how it was classified and to change it. "}
          {sel && selHome
            ? `This building is the ${String(sel.homestead_role)} of a homestead of ${
                buildings?.features.filter((f) => String(f.properties.homestead ?? "") === selHome).length ?? 0
              } buildings here, outlined in green; one meter and one drop serve it. `
            : ""}
          A green outline groups the buildings of one homestead (grey where the calibration to the census dropped it); a dark dot marks its
          meter. 
          Water points {L["block2/water_points"]?.features.length ?? 0} · facilities {L["block2/facilities"]?.features.length ?? 0} · existing
          power features {L["block2/existing_lines"]?.features.length ?? 0}. Roads, lines and water come from the open map data; an orange
          outline marks a building lit at night.
        </div>
        <div className="modes">
          <button disabled title="a later milestone">
            Draw missing buildings
          </button>
          <button disabled title="a later milestone">
            Split or merge sections
          </button>
          <button disabled title="needs a satellite imagery key">
            Classify from imagery
          </button>
        </div>
      </Block>
                </>
              ),
            },
            {
              id: "classified",
              title: "How each was classified",
              body: (
                <>
        <div className="tiles">
          <Tile label="Your edits" value={twin.overrides_applied} tag="user" sub="buildings you reclassified" />
        </div>
      <Block
        title="How each was classified"
        how="The rule that set each building's class. In most villages the cascade resolves almost entirely on size, which is why every class carries a proxy tag and a click lets you change any one of them."
      >
        <BarsH
          rows={Object.entries(twin.audit)
            .sort((a, b) => b[1] - a[1])
            .map(([k, n]) => ({ label: ruleLabel(k), value: n, color: "var(--ink-3)" }))}
          total={total}
        />
      </Block>
                </>
              ),
            },
          ]}
        />
      )}
      {/* the facilities and the people each serves (Community: "there are X people per school") */}
      {on("public-facilities") && <PublicPerPerson bySubtype={s.by_subtype} persons={s.persons} onAround={() => go("context", "around-the-site")} answer={facilityAnswer} />}
      {on("public-facilities") && ((twin.official ?? []).some((c) => c.available) && (
        <Block
          title="Public facilities from official lists"
          how="Where a ministry publishes where its schools and health units are, the twin places them from that list first, whatever a building's tags or footprint say: on the footprint that contains the listed point, else on the largest within the match distance. Your edits still win. Each list is as old as its year: a facility built since is not in it."
        >
          <div className="kv" data-testid="official-lists">
            {(twin.official ?? [])
              .filter((c) => c.available)
              .map((c) => (
                <div key={c.source} className="row">
                  <span>
                    {plainList(c.list)} <TagChip tag={"proxy" as TagName} /> <span className="vintage" title={c.note}>{c.vintage}</span>
                  </span>
                  <span>
                    {c.placed} {c.kind === "school" ? "school" : "health unit"}
                    {c.placed === 1 ? "" : "s"} placed
                    {c.no_footprint ? `, ${c.no_footprint} with no footprint near (on the map, not in the load)` : ""}
                    {c.parts ? `, ${c.parts} more building${c.parts === 1 ? "" : "s"} of the same facility` : ""}
                  </span>
                </div>
              ))}
          </div>
          <div className="note">
            {(twin.official ?? [])
              .filter((c) => c.available)
              .map((c) => `${plainList(c.list)}: describes ${c.vintage}, so a facility built since is not in it.`)
              .join(" ")}{" "}
            Their energies stay block 3's placeholders, a school's scaled by its classrooms and a health unit's by its class (tagged default).
          </div>
        </Block>
      ))}
      {on("survey-sections") && (
        <div className="tiles">
          <Tile label="Survey sections" v={s.sections} />
        </div>
      )}
      {on("survey-sections") && (
      <Block
        title="Households by survey section"
        how="Sections follow the road network's faces, merged to six to ten, the way a field team splits a village. Every building belongs to exactly one."
      >
        {/* no section table: each bar's hover gives its buildings and households */}
        <BarsH
          rows={sections.map((x) => ({
            label: `section ${x.n}`,
            value: x.households,
            hover: `Section ${x.n}: ${fmt(x.households)} households in ${fmt(x.buildings)} buildings`,
          }))}
          total={hh}
        />
      </Block>
      )}
      {sel && (
        <BuildingEditor
          key={selected}
          props={sel}
          override={overrides[String(sel.id)]}
          onClose={() => setSelected(null)}
          onApply={(ov) => {
            // held for the top bar's one run, one edit a building
            const id = String(sel.id);
            study.stage({
              id: `community.building.${id}`,
              label: ov ? `Building ${id} as ${ov.klass}${ov.subtype ? ` (${ov.subtype})` : ""}, ${ov.households} households` : `Building ${id} back to its classification`,
              page: "community",
              keys: ["run.overrides"],
              apply: (p) => {
                const next = { ...((p.overrides ?? {}) as Record<string, Override>) };
                if (ov) next[id] = ov;
                else delete next[id];
                return { overrides: next };
              },
            });
            setSelected(null);
          }}
        />
      )}
      {on("in-full") && (
        <InFull>
          <AllOutputs title="Block 2's output in full" output="block2" data={twin} />
        </InFull>
      )}
    </>
  );
}

const SERVED_BY: Record<string, string> = {
  osm_line: "a mapped distribution line within 100 m",
  gridfinder_line: "a predicted line (an estimate) within 100 m",
  dre_minigrid: "a mini-grid record in the settlement atlas",
};

const OFFICIAL: Record<string, string> = {
  misau: "the health ministry's facility list (2017)",
  ingd: "the national school network (2022)",
};

const CLASSIFICATION_THRESHOLDS = [
  ["size_min_m2", "Small footprints start at"],
  ["size_medium_m2", "Medium footprints start at"],
  ["size_large_m2", "Large footprints start at"],
  ["strip_elongation", "The shape rule looks for footprints at least", " times as long as they are wide"],
  ["roadside_m", "The position rule looks for buildings within", " of a main road"],
] as const;

function BuildingClassification({ twin: { parameters, summary } }: { twin: Twin }) {
  const thresholds = CLASSIFICATION_THRESHOLDS.flatMap(([key, before, after]) => {
    const v = parameters?.[key];
    if (v?.status !== "computed" || !Number.isFinite(v.value)) return [];
    return [{ key, before, after, v: { ...v, note: v.note ? readerText(v.note) : null } }];
  });
  const roof = summary.roof_material;

  return (
    <>
      <p className="note">
        A tag from Overture or OpenStreetMap always takes priority over size, shape and position.
        When there is no tag, those rules decide the building's type. Your edits are applied last.
        The imagery classifier for roofs and buildings of uncertain type needs a satellite key.
      </p>
      {thresholds.length > 0 && (
        <p className="note">
          {thresholds.map(({ key, before, after, v }) => (
            <Fragment key={key}>
              {before} <Num v={v} />{after}.{" "}
            </Fragment>
          ))}
        </p>
      )}
      <p className="note">
        Roof material: {roof?.status === "computed" && roof.value != null && roof.value !== ""
          ? <Num v={{ ...roof, note: roof.note ? readerText(roof.note) : null }} />
          : "not classified in this run (the imagery classifier needs a satellite key)."}
      </p>
    </>
  );
}

/** An official list a building was placed from, by what it is ("ingd-schools@2022-12-22" is the
 * national school network), never its id. */
function officialList(source: unknown): string {
  return OFFICIAL[String(source).split(/[-@]/)[0]] ?? "an official list";
}

/** The run's name for an official list in a reader's words: the ministry's or the network's
 * name, not its acronym ("MISAU master health facility list"). */
export function plainList(list: string): string {
  return list
    .replace(/\bMISAU master health facility list\b/g, "The health ministry's facility list")
    .replace(/\bINGD national school network\b/g, "The national school network")
    .replace(/\bMISAU\b/g, "health ministry")
    .replace(/\bINGD\b/g, "national");
}

export function ruleLabel(rule: string): string {
  const [kind, what, part] = rule.split(":");
  if (kind === "official") {
    const list = OFFICIAL[what] ?? what;
    return part === "part" ? `official list: part of a facility in ${list}` : `official list: ${list}`;
  }
  const kinds: Record<string, string> = {
    tag: "tagged",
    size: "size",
    shape: "shape",
    position: "position",
    manual: "your edit",
  };
  return `${kinds[kind] ?? kind}${what ? `: ${what}` : ""}`;
}

function BuildingEditor({
  props: p,
  override,
  onApply,
  onClose,
}: {
  props: Props;
  override?: Override;
  onApply: (ov: Override | null) => void;
  onClose: () => void;
}) {
  const [klass, setKlass] = useState(String(p.class));
  const [subtype, setSubtype] = useState(String(p.subtype));
  const [hh, setHh] = useState(String(p.households));
  const changed = klass !== p.class || subtype !== p.subtype || Number(hh) !== Number(p.households);
  return (
    <Block title="Selected building">
      <div data-testid="building-editor" className="block">
      <div className="row">
        <span className="grow" />
        {/* a button, not a link the eye misses */}
        <button data-testid="building-editor-close" onClick={onClose}>
          <span aria-hidden="true">✕ </span>Close
        </button>
      </div>
      <KV
        rows={[
          ["Classified by", `${ruleLabel(String(p.class_rule))} (confidence ${Number(p.class_confidence).toFixed(2)})`],
          ["Footprint", `${Math.round(Number(p.area_m2))} m², ${String(p.size_class)}`],
          ["Night-light score", p.hrea === null ? "–" : Number(p.hrea).toFixed(2)],
          [
            "Lit, served",
            `${p.lit ? "lit" : "not lit"}, ${
              p.served
                ? `excluded as served (${SERVED_BY[String(p.served_by)] ?? "its homestead's building"})`
                : p.lit && SERVED_BY[String(p.served_by)]
                  ? `not excluded; evidence: ${SERVED_BY[String(p.served_by)]}`
                  : "not served"
            }`,
          ],
          ["Section", String(Number(p.section) + 1)],
        ]}
      />
      <div className="row">
        <select
          value={klass}
          onChange={(e) => {
            setKlass(e.target.value);
            setSubtype(SUBTYPES[e.target.value]?.[0] ?? "");
            if (e.target.value !== "residential") setHh("0");
          }}
        >
          {Object.keys(SUBTYPES).map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <select value={subtype} onChange={(e) => setSubtype(e.target.value)}>
          {(SUBTYPES[klass] ?? [subtype]).map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <input
          type="number"
          min={0}
          max={40}
          value={hh}
          onChange={(e) => setHh(e.target.value)}
          style={{ width: 70 }}
          title="households"
        />
        <span className="note">households</span>
      </div>
      <div className="row">
        <button
          className="primary"
          disabled={!changed}
          onClick={() => onApply({ klass, subtype, households: Number(hh) })}
        >
          Keep this edit
        </button>
        {override && <button onClick={() => onApply(null)}>Undo my edit</button>}
      </div>
      <p className="note">A kept edit is counted on the Run button at the top, whose list says what it re-runs; the rest comes back from the cache.</p>
      </div>
    </Block>
  );
}

/** Public facilities' takeaway: each kind's count, and the people for each school and each health
 * unit, from the twin's people and its public buildings. */
export function PublicPerPerson({ bySubtype, persons, onAround, answer = null }: { bySubtype: Record<string, number>; persons: Value; onAround: () => void; answer?: Record<string, unknown> | null }) {
  const n = (k: string) => bySubtype[`public/${k}`] ?? 0;
  const people = typeof persons.value === "number" ? persons.value : null;
  // the run's own counts and ratios where it answers, else the twin's summary
  const school = ratioOf(answer, "school");
  const healthOf = ratioOf(answer, "health");
  const clinic = ratioOf(answer, "clinic");
  const per = (count: number, kind: { count: number | null; perFacility: number | null }) =>
    answer && kind.count !== null ? (kind.perFacility !== null ? Math.round(kind.perFacility) : null) : people !== null && count > 0 ? Math.round(people / count) : null;
  const schools = answer && school.count !== null ? school.count : n("school");
  const health = answer && healthOf.count !== null ? healthOf.count : n("health");
  const others = ["religious", "admin", "market"].reduce((a, k) => a + n(k), 0);
  return (
    <div data-testid="public-per-person">
      <div className="tiles">
        <Tile label="schools" value={schools} digits={0} tag="proxy" />
        <Tile label="health units" value={health} digits={0} tag="proxy" />
        <Tile label="people per school" value={per(schools, school)} digits={0} tag="proxy" sub={schools ? undefined : "no school here"} />
        <Tile label="people per health unit" value={per(health, healthOf)} digits={0} tag="proxy" sub={health ? undefined : "no health unit here"} />
      </div>
      <p className="note">
        {people !== null ? `About ${fmt(people, 0)} people live here` : "The people here are not counted yet"}, with {schools} school
        {schools === 1 ? "" : "s"}, {health} health unit{health === 1 ? "" : "s"} and {others} other public building{others === 1 ? "" : "s"} (places
        of worship, administration, markets)
        {clinic.count !== null && health > 0
          ? `; ${clinic.count === 0 ? "none" : clinic.count} of the health units ${clinic.count === 1 || clinic.count === 0 ? "is a clinic or health centre" : "are clinics or health centres"}`
          : ""}
        . Where people go for
        the facilities the site has not, and how far, is on{" "}
        <button className="link" onClick={onAround}>
          Context, Around the site
        </button>
        .
      </p>
      <NearestOutside answer={answer} />
    </div>
  );
}
