import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { GeoJsonLayer } from "@deck.gl/layers";
import { api, type SearchHit, type StudyArea } from "../api";
import { Num } from "../components/Num";
import { Block, Headline, KV, PageHead, ScrollBox, Tile } from "../components/ui";
import { siteAnswer } from "../answers";
import { SiteCardGroups } from "./siteCardGroups";
import { circlePreview, siteLayer, type FlyTo } from "../map/MapView";
import type { PageProps } from "../App";
import { ENTRY_MODE, cardRows, plainSiteNote } from "./siteCard";
import type { DrePanel as Panel, Value } from "../types";
import { DreOutlineLegend, GridLegend } from "./legends";
import { DrePanelShown, atlasFigures, useDrePanel } from "../components/DrePanel";
import { useNarrativeExtra } from "../narrativeExtra";
import { boxOf, drawnWords, outlineColor, outlineTip, outlinesOf } from "../dreOutlines";
import { RADIUS_MAX_M, RADIUS_MIN_M, RADIUS_STEP_M, radiusNote } from "./radius";
import { MAX_PICKS, areaLine, distanceWords, pickOf, refusalWords, togglePick, type AtlasPick } from "./atlasCombine";
import type { PickingInfo } from "@deck.gl/core";

// the DRE Atlas outlines, coloured by buildings
const ATLAS_RAMP: [number, [number, number, number]][] = [
  [0, [253, 219, 199]],
  [50, [244, 165, 130]],
  [200, [214, 96, 77]],
  [500, [178, 24, 43]],
  [1500, [103, 0, 31]],
];
export function atlasColor(n: number): [number, number, number] {
  let c = ATLAS_RAMP[0][1];
  for (const [t, col] of ATLAS_RAMP) if (n >= t) c = col;
  return c;
}
const ATLAS_MIN_ZOOM = 11;
import { AS_OF_MIN, AS_OF_NOTE, hitName, studyName } from "../newStudy";
import { FirstRunCard } from "./firstRun";
import { clearPick, estimateLine, peekPick, proposesPick, type SitePick } from "../findSites";

type AtlasFeature = GeoJSON.Feature<GeoJSON.Geometry, Record<string, unknown>>;

type Tool = "none" | "draw" | "pin" | "cluster" | "combine";

export function SitePage({ study, config, setMap, tab }: PageProps) {
  // the sections of the tab on screen; with no site yet the page opens on picking one
  const on = (t: string) => tab === t;
  const [tool, setTool] = useState<Tool>("none");
  // a study needs a name: the field takes the name a search, the atlas or the settlement under a
  // drawn site suggests, the user can change it, and no site is fixed while it is empty
  const [name, setName] = useState("");
  const [typed, setTyped] = useState(false);
  const [suggested, setSuggestedRaw] = useState<string | null>(null);
  const setSuggested = (n: string | null) => {
    setSuggestedRaw(n);
    if (n && !typed) setName(n);
  };
  // a site given while the name is empty waits here until the study has one
  const [held, setHeld] = useState<{ req: Parameters<typeof study.createSite>[0] } | { file: File; crs?: string } | null>(null);
  const nameField = useRef<HTMLInputElement>(null);
  const [asOf, setAsOf] = useState<string>("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [preview, setPreview] = useState<GeoJSON.Geometry | null>(null);
  // where the map flies on a search hit, and a note when coordinates were read in the other order
  const [fly, setFly] = useState<FlyTo | null>(null);
  const [searchNote, setSearchNote] = useState<string | null>(null);
  const [pin, setPin] = useState<[number, number] | null>(null);
  const [radius, setRadius] = useState(500);
  const [over, setOver] = useState(false);
  const [crsFor, setCrsFor] = useState<File | null>(null);
  const [crs, setCrs] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  // the DRE Atlas entry path: the outlines in view, the one proposed, and the settlement
  // an edited outline comes from the settlement atlas is on by default while there is no site yet,
  // a new study, and shows once the map is zoomed in far enough to read it; with a site the reader
  // turns it on. A choice the reader makes holds either way.
  const [atlasChoice, setAtlasChoice] = useState<boolean | null>(null);
  const [atlas, setAtlas] = useState<AtlasFeature[]>([]);
  const [atlasNote, setAtlasNote] = useState<string | null>(null);
  const [proposal, setProposal] = useState<AtlasFeature | null>(null);
  const [editFrom, setEditFrom] = useState<string | null>(null);
  // several nearby atlas settlements as one study: the picks, and the server's study area for
  // exactly these picks or its reason for refusing them; the page makes no outline itself
  const [picks, setPicks] = useState<AtlasPick[]>([]);
  const [studyAreas, setStudyAreas] = useState<Record<string, { area: StudyArea | null; refused: string | null }>>({});
  const view = useRef<{ bbox: [number, number, number, number]; zoom: number } | null>(null);
  // a settlement picked on Find sites ("Run a study here"): the atlas on, the map flown to it, its
  // name suggested and its outline proposed once in view, with the study's estimate. A community
  // comes with its outlines picked in the combine step, which asks the server for their study area
  // or its refusal. The site is fixed only on the page's own button, as for any atlas pick, and its
  // first run waits for Run
  const [pick] = useState<SitePick | null>(() => peekPick());
  useEffect(() => {
    if (!pick) return;
    clearPick(pick);
    setAtlasChoice(true);
    if (pick.name) setSuggested(pick.name);
    setFly({ lon: pick.lon, lat: pick.lat, zoom: 14, key: `find-sites:${pick.dreId}` });
    if (pick.members && pick.members.length >= 2) {
      setPicks(pick.members.slice(0, MAX_PICKS));
      setTool("combine");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pick]);

  const year = asOf ? Number(asOf) : null;
  // the study's name: what the field holds, prefilled with the suggestion and editable
  const named = name.trim() || null;
  const base = { name: named, as_of_year: year };
  const site = study.site;
  const combining = tool === "combine" && on("pick-the-site");
  const atlasOn = combining || (atlasChoice ?? !site);
  const pickKey = picks.map((p) => p.id).join(",");
  // the server's answer for the picks on screen, never an earlier set's; each set is asked once
  const shownArea = combining ? (studyAreas[pickKey] ?? null) : null;
  // Built on the DRE Atlas: the run's panel, and every settlement the outline touches drawn on the
  // map from the atlas's own outlines (Site: "every atlas polygon")
  const dreTab = tab === "built-on-the-dre-atlas";
  const dre = useDrePanel(study.runId, Boolean(study.blocks.block2) && dreTab);
  // the finding sentence names the atlas entry the outline started from and the people it records
  useNarrativeExtra("site/built-on-the-dre-atlas", atlasFigures(dre));
  const [touched, setTouched] = useState<{ runId: string; fc: GeoJSON.FeatureCollection } | null>(null);
  const siteBox = boxOf(site?.geometry ?? null);
  const boxKey = siteBox?.join(",") ?? "";
  const wantOutlines = dreTab && Boolean(study.runId) && (dre?.overlaps?.length ?? 0) > 0 && Boolean(siteBox);
  useEffect(() => {
    const runId = study.runId;
    if (!wantOutlines || !runId || !siteBox || touched?.runId === runId) return;
    let live = true;
    api
      .dreSettlements(siteBox)
      .then((fc) => live && setTouched({ runId, fc }))
      .catch(() => live && setTouched({ runId, fc: { type: "FeatureCollection", features: [] } }));
    return () => {
      live = false;
    };
    // the box is keyed by its text, so a new object for the same site asks nothing
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wantOutlines, study.runId, boxKey, touched?.runId]);
  const outlines = useMemo(
    () => (dreTab && touched?.runId === study.runId ? outlinesOf(touched.fc, dre?.overlaps) : []),
    [dreTab, touched, study.runId, dre],
  );
  // read where the map's view callback runs, which can hold an earlier render's value
  const atlasLive = useRef(atlasOn);
  atlasLive.current = atlasOn;
  // the same for the combine step, and whether Find sites' pick was proposed already: it is
  // proposed once, never while combining
  const combiningLive = useRef(combining);
  combiningLive.current = combining;
  const pickProposed = useRef(false);
  useEffect(() => {
    if (!combining || !picks.length || studyAreas[pickKey]) return;
    let live = true;
    const key = pickKey;
    api
      .dreStudyArea(picks.map((p) => p.id))
      .then((area) => live && setStudyAreas((all) => ({ ...all, [key]: { area, refused: null } })))
      .catch((e: unknown) => live && setStudyAreas((all) => ({ ...all, [key]: { area: null, refused: refusalWords(e) } })));
    return () => {
      live = false;
    };
    // the picks are keyed by their ids, so the same set asks once
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [combining, pickKey]);
  const areaName = shownArea?.area?.name ?? null;
  useEffect(() => {
    if (areaName) setSuggested(areaName);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [areaName]);
  const togglePicked = (p: AtlasPick | null) => {
    if (!p || study.busy) return;
    setPicks((now) => togglePick(now, p));
  };
  const startCombined = () => {
    if (!shownArea?.area || picks.length < 2) return;
    setTool("none");
    create({ mode: "dre_atlas", dre_ids: picks.map((p) => p.id), ...base, name: named ?? shownArea.area.name });
  };
  // every way in creates the site here, and a search's pin goes with it
  const create = (req: Parameters<typeof study.createSite>[0]) => {
    setPreview(null);
    setProposal(null);
    const n = req.name?.trim() || named;
    if (!n) {
      // no unnamed study: hold the site, suggest the settlement it covers, ask for the name
      setHeld({ req });
      void suggestFor(req);
      nameField.current?.focus();
      return;
    }
    setHeld(null);
    void study.createSite({ ...req, name: n });
  };
  // the settlement a drawn site or a pin covers, from the DRE Atlas outlines around it, as the
  // name's suggestion (the largest first)
  const suggestFor = async (req: Parameters<typeof study.createSite>[0]) => {
    if (suggested) return;
    const pt = req.point ?? null;
    const ring = req.geometry && req.geometry.type === "Polygon" ? req.geometry.coordinates[0] : null;
    const pad = 0.005;
    const bbox: [number, number, number, number] | null = ring
      ? [Math.min(...ring.map((c) => c[0])), Math.min(...ring.map((c) => c[1])), Math.max(...ring.map((c) => c[0])), Math.max(...ring.map((c) => c[1]))]
      : pt
        ? [pt[0] - pad, pt[1] - pad, pt[0] + pad, pt[1] + pad]
        : null;
    if (!bbox) return;
    try {
      const fc = await api.dreSettlements(bbox);
      const hit = fc.features.find((f) => typeof f.properties?.village_name === "string" && String(f.properties.village_name).trim());
      if (hit) setSuggested(String(hit.properties!.village_name).trim());
    } catch {
      // no suggestion: the user types the name
    }
  };
  const startHeld = () => {
    if (!held || !named) return;
    if ("req" in held) create({ ...held.req, name: named });
    else void upload(held.file, held.crs);
  };

  const onDrawn = (polygon: GeoJSON.Polygon) => {
    setTool("none");
    if (editFrom) {
      // the Atlas outline as the user redrew it: the settlement stays the entry, edited
      const id = editFrom;
      setEditFrom(null);
      create({ mode: "dre_atlas", dre_id: id, geometry: polygon, ...base });
      return;
    }
    create({ mode: "draw", geometry: polygon, ...base });
  };

  const loadAtlas = () => {
    const v = view.current;
    if (!atlasLive.current || !v) return;
    if (v.zoom < ATLAS_MIN_ZOOM) {
      setAtlas([]);
      setAtlasNote("Zoom in to see the settlement atlas.");
      return;
    }
    api
      .dreSettlements(v.bbox)
      .then((fc) => {
        setAtlas(fc.features as AtlasFeature[]);
        if (proposesPick(pick, pickProposed.current, combiningLive.current)) {
          const f = (fc.features as AtlasFeature[]).find((x) => x.properties?.geohash === pick?.dreId);
          if (f) {
            pickProposed.current = true;
            setProposal((p) => p ?? f);
          }
        }
        setAtlasNote(
          fc.too_large
            ? "Zoom in to see the settlement atlas."
            : fc.truncated
              ? `The ${fc.features.length} largest of ${fc.count} settlements in view; zoom in for the rest.`
              : fc.features.length
                ? null
                : "No settlement atlas entry in view.",
        );
      })
      .catch((e: unknown) => setAtlasNote(e instanceof Error ? e.message : String(e)));
  };
  const onView = (bbox: [number, number, number, number], zoom: number) => {
    view.current = { bbox, zoom };
    loadAtlas();
  };
  useEffect(() => {
    if (atlasOn) loadAtlas();
    else {
      setAtlas([]);
      setProposal(null);
      setAtlasNote(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [atlasOn]);

  const startFromAtlas = (dreId: string, atlasName?: string) => {
    create({ mode: "dre_atlas", dre_id: dreId, ...base, name: named ?? atlasName?.trim() ?? null });
  };
  const onPoint = (p: [number, number]) => {
    setPin(p);
    if (tool === "cluster") {
      setTool("none");
      create({ mode: "point_cluster", point: p, ...base });
    }
  };

  const picked = new Set(picks.map((p) => p.id));
  const layers = useMemo(
    () => [
      ...siteLayer(site?.geometry ?? null),
      ...(preview && !combining
        ? [
            new GeoJsonLayer({
              id: "search-preview",
              data: { type: "Feature", geometry: preview, properties: {} } as GeoJSON.Feature,
              stroked: true,
              filled: true,
              getFillColor: [230, 126, 34, 30],
              getLineColor: [230, 126, 34, 220],
              getLineWidth: 2,
              lineWidthUnits: "pixels",
              getPointRadius: 6,
              pointRadiusUnits: "pixels",
            }),
          ]
        : []),
      ...(!combining && (tool === "pin" || (pin && !site)) ? circlePreview(pin, radius) : []),
      ...(outlines.length
        ? [
            new GeoJsonLayer({
              id: "dre-touched",
              data: { type: "FeatureCollection", features: outlines } as GeoJSON.FeatureCollection,
              stroked: true,
              filled: true,
              getFillColor: (f: GeoJSON.Feature) => [...outlineColor(f), 30] as [number, number, number, number],
              getLineColor: (f: GeoJSON.Feature) => [...outlineColor(f), 230] as [number, number, number, number],
              getLineWidth: (f: GeoJSON.Feature) => ((f.properties as { overlap?: { role?: string } }).overlap?.role === "site" ? 2.5 : 1.5),
              lineWidthUnits: "pixels",
              pickable: tool === "none",
            }),
          ]
        : []),
      ...(atlas.length
        ? [
            new GeoJsonLayer({
              id: "dre-atlas",
              data: { type: "FeatureCollection", features: atlas } as GeoJSON.FeatureCollection,
              stroked: true,
              filled: true,
              getFillColor: (f: AtlasFeature) => [...atlasColor(Number(f.properties.num_buildings ?? 0)), 90],
              getLineColor: (f: AtlasFeature) =>
                (combining ? picked.has(String(f.properties.geohash)) : proposal && f.properties.geohash === proposal.properties.geohash)
                  ? [42, 36, 32, 255]
                  : [120, 40, 40, 200],
              getLineWidth: (f: AtlasFeature) =>
                (combining ? picked.has(String(f.properties.geohash)) : proposal && f.properties.geohash === proposal.properties.geohash) ? 3 : 1,
              lineWidthUnits: "pixels",
              pickable: tool === "none" || combining,
              onClick: (info: PickingInfo) => {
                const f = info.object as AtlasFeature | undefined;
                if (!f) return;
                if (combining) togglePicked(pickOf(f.properties.geohash, f.properties.village_name));
                else setProposal(f);
              },
              updateTriggers: {
                getLineColor: [proposal?.properties.geohash, combining, pickKey],
                getLineWidth: [proposal?.properties.geohash, combining, pickKey],
              },
            }),
          ]
        : []),
      // the outline the server makes from the picks, as the site would be made from it
      ...siteLayer(shownArea?.area?.geometry ?? null, "atlas-combined-preview"),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [site, preview, pin, radius, tool, atlas, proposal, outlines, combining, pickKey, shownArea, study.busy],
  );

  const hint = combining
    ? "Click settlements on the map to add them to the study, or click one again to take it out."
    : tool === "draw"
      ? "Click to add corners. Double-click or click the first corner to close. Esc cancels."
      : tool === "pin"
        ? "Click the map to drop a pin, then set the radius."
        : tool === "cluster"
          ? "Click inside the settlement: the site follows its buildings."
          : null;

  useEffect(() => {
    setMap({
      layers,
      hint,
      drawMode: tool === "draw" ? "polygon" : tool === "pin" || tool === "cluster" ? "point" : "none",
      onDrawn,
      onPoint,
      showTiles: true,
      legend: (
        <>
          {outlines.length > 0 && <DreOutlineLegend />}
          <GridLegend national />
        </>
      ),
      flyTo: fly,
      onView,
      tooltip: (info: PickingInfo) => {
        const f = info.object as AtlasFeature | undefined;
        if (f && info.layer?.id === "dre-touched") return outlineTip(f);
        if (!f || info.layer?.id !== "dre-atlas") return null;
        const p = f.properties;
        return [
          String(p.village_name),
          `${String(p.num_buildings)} buildings, ${String(p.population)} people`,
          `${String(p.distance_to_existing_transmission_lines)} km to the grid`,
          `The atlas's demand estimate: ${String(p.demand)} kWh a day`,
          combining
            ? picks.some((x) => x.id === String(p.geohash))
              ? "Click to take it out of the study"
              : "Click to add it to the study"
            : "Click to propose its outline",
        ].join("\n");
      },
    });
    // handlers read the latest state through the closure
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layers, hint, tool, name, asOf, setMap, fly, atlasOn, editFrom, outlines.length, combining, pickKey]);

  // fly to a hit at its kind's zoom: a place 14, an address 16, coordinates 15
  const flyTo = (h: SearchHit) => {
    setFly({ lon: h.lon, lat: h.lat, zoom: h.zoom ?? 14, key: `${h.osm}:${Date.now()}` });
    // a place's name is the study's suggested name; coordinates suggest none
    if (h.kind !== "coordinates") setSuggested(hitName(h));
    setPreview(h.geojson ?? { type: "Point", coordinates: [h.lon, h.lat] });
  };

  const search = async () => {
    if (!query.trim()) return;
    setSearching(true);
    setHits(null);
    setSearchNote(null);
    try {
      const r = await api.search(query);
      setHits(r.results);
      const first = r.results[0];
      // coordinates fly at once, with the pin dropped there for a circle
      if (first && first.kind === "coordinates") {
        flyTo(first);
        setPin([first.lon, first.lat]);
        setSearchNote(first.note ?? null);
      } else if (first && r.results.length === 1) flyTo(first);
    } catch (e) {
      study.setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSearching(false);
    }
  };

  const upload = async (file: File, withCrs?: string) => {
    if (!named) {
      setHeld({ file, crs: withCrs });
      nameField.current?.focus();
      return;
    }
    setHeld(null);
    const r = await study.uploadSite(file, { crs: withCrs, name: named, as_of_year: year });
    if (!r.ok && r.crsRequired) setCrsFor(file);
    else setCrsFor(null);
  };

  const twin = study.blocks.block2;
  const card = site?.site;
  return (
    <>
      <PageHead page="site" n={1} title="Site" question="Where exactly is the community?" />
      {/* a site fixed with no run yet: the first run waits for Run */}
      {study.firstRun && <FirstRunCard study={study} config={config} />}
      {on("site-card") && card && (
        <Headline
          tiles={
            <>
              <Tile label="area, geodesic" v={card.area_km2} digits={2} />
              {card.buildings ? (
                <Tile label="buildings, counted before the run" v={card.buildings} digits={0} />
              ) : (
                <Tile label="buildings, from the prepared layers" v={twin?.summary.buildings ?? null} digits={0} />
              )}
            </>
          }
        >
          {siteAnswer(card, twin ? Number(twin.summary.buildings.value ?? 0) : null)}
        </Headline>
      )}
      {on("site-card") && card && (
        <SiteCardGroups card={card} byClass={twin?.summary.by_class ?? null} />
      )}
      {on("pick-the-site") && (
      <Block title="Change the site">
        <div className="row">
          <input
            ref={nameField}
            type="text"
            className="grow"
            aria-label="Study name"
            aria-required="true"
            data-testid="study-name"
            placeholder="Study name (required)"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setTyped(true);
            }}
            style={{ fontFamily: "var(--body)" }}
          />
          {held && (
            <button className="primary" data-testid="start-held" disabled={!named} onClick={startHeld}>
              Use this site
            </button>
          )}
        </div>
        {/* the name is required: prefilled with the suggestion, which the user can change; a site
           given without one waits for it */}
        {held && !named ? (
          <p className="error" role="alert" data-testid="name-needed">
            Name the study to fix its site{suggested ? "" : ": no settlement name was found here, so type one"}.
          </p>
        ) : held ? (
          <p className="note" data-testid="name-held">
            The site is ready. Check the name, then press Use this site. Nothing runs until you press Run the study.
          </p>
        ) : (
          <p className="note" data-testid="name-required">
            {suggested && name.trim() === suggested
              ? "The name comes from your search or the settlement here. Change it if you like."
              : "A study needs a name: the site you pick suggests one."}
          </p>
        )}
        <details className="more advanced">
          <summary>Advanced</summary>
          <label className="row">
            <span>As of</span>
            <input
              type="number"
              style={{ width: 96, fontFamily: "var(--body)" }}
              aria-label="As of"
              min={AS_OF_MIN}
              max={new Date().getFullYear()}
              value={asOf}
              onChange={(e) => setAsOf(e.target.value)}
            />
          </label>
          <p className="note">{AS_OF_NOTE}</p>
        </details>
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            void search();
          }}
        >
          <input
            type="search"
            data-tour="find-place"
            className="grow"
            placeholder="Search a place, an address, coordinates (lat, lon) or a settlement atlas entry"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" disabled={searching}>
            {searching ? "Searching…" : "Search a place"}
          </button>
        </form>
        {hits && hits.length === 0 && <p className="note">Nothing found.</p>}
        {searchNote && <div className="callout info">Coordinates {searchNote}.</div>}
        {hits && hits.length > 0 && (
          <ul className="results">
            {hits.map((h) => {
              const polygonal =
                h.geojson && (h.geojson.type === "Polygon" || h.geojson.type === "MultiPolygon");
              return (
                <li key={h.osm} onMouseEnter={() => setPreview(h.geojson ?? { type: "Point", coordinates: [h.lon, h.lat] })}>
                  <button className="link" onClick={() => flyTo(h)} title="fly there">
                    {/* a settlement's hit names its atlas plainly; the attribution line below credits it */}
                    {h.display_name.replace(/\bDRE Atlas\b/g, "settlement atlas")}
                  </button>
                  <div className="actions">
                    <button onClick={() => flyTo(h)}>Go there</button>
                    {h.kind === "dre" && h.dre_id && !combining && (
                      <button onClick={() => startFromAtlas(h.dre_id!, h.name)}>Use its outline in the atlas</button>
                    )}
                    {h.kind === "dre" && h.dre_id && combining && (
                      <button disabled={Boolean(study.busy)} onClick={() => togglePicked(pickOf(h.dre_id, h.name))}>
                        {picked.has(h.dre_id) ? "Take it out of the study" : "Add it to the study"}
                      </button>
                    )}
                    {polygonal && (
                      <button
                        onClick={() =>
                          create({
                            mode: "search",
                            geometry: h.geojson!,
                            source_label: h.osm,
                            ...base,
                            name: studyName(name, hitName(h)),
                          })
                        }
                      >
                        Use its outline
                      </button>
                    )}
                    <button
                      onClick={() => {
                        setPin([h.lon, h.lat]);
                        setTool("pin");
                        setPreview(null);
                        if (h.kind !== "coordinates") setSuggested(hitName(h));
                      }}
                    >
                      Circle around it
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {hits && hits.some((h) => h.kind !== "coordinates" && h.kind !== "dre") && (
          <p className="note">Search by Nominatim, © OpenStreetMap contributors.</p>
        )}
        {hits && hits.some((h) => h.kind === "dre") && <p className="note">DRE Atlas settlements by VIDA, CC BY 4.0.</p>}
        <div className="modes" data-tour="choose-area">
          <button className={tool === "draw" ? "on" : ""} onClick={() => setTool(tool === "draw" ? "none" : "draw")}>
            Draw a polygon
          </button>
          <button className={tool === "pin" ? "on" : ""} onClick={() => setTool(tool === "pin" ? "none" : "pin")}>
            Pin and radius
          </button>
          <button
            className={tool === "cluster" ? "on" : ""}
           
            onClick={() => setTool(tool === "cluster" ? "none" : "cluster")}
            title="the buildings around a pin, clustered at 150 m, capped at 5 km²"
          >
            Settlement at a pin
          </button>
          <button onClick={() => fileInput.current?.click()}>
            Upload a file
          </button>
          <button
            className={atlasOn ? "on" : ""}
            onClick={() => setAtlasChoice(!atlasOn)}
            title="the settlements in view from the settlement atlas, coloured by buildings: click one to start from it"
          >
            Start from the settlement atlas
          </button>
          {/* combining is part of the atlas's way in, so it shows while the atlas is on: a new
              study, or a reader who turned it on (the Site's one screen holds either way) */}
          {atlasOn && (
            <button
              className={combining ? "on" : ""}
              data-testid="atlas-combine-button"
              onClick={() => {
                setProposal(null);
                setTool(combining ? "none" : "combine");
              }}
              title="several nearby settlements from the settlement atlas as one study"
            >
              Combine nearby settlements
            </button>
          )}
        </div>
        {atlasOn && atlasNote && <p className="note">{atlasNote}</p>}
        {atlasOn && !proposal && !atlasNote && !combining && (
          <p className="note">Click a settlement on the map to propose its outline as the study site.</p>
        )}
        {/* one outline's proposal never shows beside the combine step: its "Use this outline" would
           start a study of that outline alone */}
        {proposal && !combining && (
          <div className="callout info" data-testid="atlas-proposal">
            <b>{String(proposal.properties.village_name)}</b>{" · "}
            {String(proposal.properties.num_buildings)} buildings, {String(proposal.properties.population)} people,{" "}
            {String(proposal.properties.distance_to_existing_transmission_lines)} km to the grid, the atlas's demand estimate{" "}
            {String(proposal.properties.demand)} kWh a day. The outlines are alpha shapes and often cut the edge of a
            village: use it as it is, or redraw it around the buildings.
            {pick && pick.dreId === String(proposal.properties.geohash) && (
              <span data-testid="find-sites-estimate">
                {" "}
                Picked on Find sites. {pick.note ? `${pick.note} ` : ""}
                {estimateLine(pick.estimate)}
              </span>
            )}
            <div className="row" style={{ marginTop: 6 }}>
              <button className="primary" onClick={() => startFromAtlas(String(proposal.properties.geohash), String(proposal.properties.village_name))}>
                Use this outline
              </button>
              <button
                onClick={() => {
                  setEditFrom(String(proposal.properties.geohash));
                  setSuggested(String(proposal.properties.village_name));
                  setTool("draw");
                }}
              >
                Redraw it, then use
              </button>
              <button
                data-testid="atlas-add-nearby"
                onClick={() => {
                  const first = pickOf(proposal.properties.geohash, proposal.properties.village_name);
                  setPicks(first ? [first] : []);
                  setProposal(null);
                  setTool("combine");
                }}
              >
                Add nearby settlements
              </button>
              <button className="link" onClick={() => setProposal(null)}>
                cancel
              </button>
            </div>
          </div>
        )}
        {combining && (
          <div className="callout info atlas-combine" data-testid="atlas-combine">
            <p>
              <b>Combine nearby settlements.</b> Click settlements on the map to add them, or click one again to take it out. The
              server joins their outlines into one study area, or says why it cannot: the parts must be close enough for one
              low-voltage network.
            </p>
            {picks.length > 0 ? (
              <ul className="atlas-picks" data-testid="atlas-picks">
                {picks.map((p) => {
                  const away = shownArea?.area ? distanceWords(shownArea.area, p.id) : null;
                  return (
                    <li key={p.id}>
                      <span>{p.name}</span>
                      {away && <span className="note"> · {away}</span>}
                      <button className="link" disabled={Boolean(study.busy)} onClick={() => togglePicked(p)} aria-label={`Take ${p.name} out of the study`}>
                        take out
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="note">No settlement picked yet.</p>
            )}
            {pick?.members && pick.members.length >= 2 && pickKey === pick.members.map((m) => m.id).join(",") && (
              <p className="note" data-testid="find-sites-community">
                Picked on Find sites: a community of {pick.members.length} outlines. {estimateLine(pick.estimate)}
              </p>
            )}
            {picks.length > 0 && !shownArea && <p className="note">Reading the study area…</p>}
            {shownArea?.area && <p data-testid="atlas-area">{areaLine(shownArea.area)}</p>}
            {shownArea?.area?.warnings.map((w) => (
              <p className="note" key={w}>
                {w}
              </p>
            ))}
            {shownArea?.refused && (
              <p className="error" role="alert" data-testid="atlas-refused">
                {shownArea.refused}
              </p>
            )}
            {picks.length === 1 && <p className="note">Pick a second settlement to combine. For one settlement alone, use its outline.</p>}
            {picks.length >= MAX_PICKS && <p className="note">A study takes at most {MAX_PICKS} settlements.</p>}
            <div className="row" style={{ marginTop: 6 }}>
              <button
                className="primary"
                data-testid="atlas-combine-start"
                disabled={picks.length < 2 || !shownArea?.area || Boolean(study.busy)}
                onClick={startCombined}
              >
                Use these {picks.length} settlements
              </button>
              <button className="link" onClick={() => setTool("none")}>
                cancel
              </button>
            </div>
            {shownArea?.area && <p className="note">{shownArea.area.source}.</p>}
          </div>
        )}
        {editFrom && tool === "draw" && (
          <p className="note">Redraw the outline around the buildings; the site keeps the atlas's settlement as its entry, marked edited.</p>
        )}
        {(tool === "pin" || (pin && !site)) && (
          <div className="row">
            <span className="note">Radius</span>
            <input
              type="range"
              min={RADIUS_MIN_M}
              max={RADIUS_MAX_M}
              step={RADIUS_STEP_M}
              value={radius}
              className="grow"
              onChange={(e) => setRadius(Number(e.target.value))}
            />
            <span className="num">{radius} m</span>
            <span className="note grow">
              {pin ? `${pin[1].toFixed(5)}, ${pin[0].toFixed(5)}` : "Click the map to drop the pin."}
            </span>
            <button
              className="primary"
              disabled={!pin}
              onClick={() => {
                if (!pin) return;
                setTool("none");
                create({ mode: "point_radius", point: pin, radius_m: radius, ...base });
              }}
            >
              Use this circle
            </button>
            {/* a placed pin can be taken back (Home and New study); the tool stays on, so the next
               click drops a new one */}
            {pin && (
              <button data-testid="remove-pin" onClick={() => setPin(null)}>
                Remove the pin
              </button>
            )}
          </div>
        )}
        {(tool === "pin" || (pin && !site)) && radiusNote(radius) && (
          <p className="note">{radiusNote(radius)}</p>
        )}
        <div
          className={`drop${over ? " over" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            const f = e.dataTransfer.files[0];
            if (f) void upload(f);
          }}
        >
          Drop GeoJSON, KML, a zipped shapefile, GeoPackage or a CSV of coordinates here
          <input
            ref={fileInput}
            type="file"
            hidden
            accept=".geojson,.json,.kml,.zip,.gpkg,.csv"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void upload(f);
              e.target.value = "";
            }}
          />
        </div>
        {crsFor && (
          <div className="callout">
            The shapefile has no .prj, so its coordinate system is unknown. Enter the EPSG code it uses.
            <div className="row" style={{ marginTop: 6 }}>
              <input type="text" placeholder="EPSG:32736" value={crs} onChange={(e) => setCrs(e.target.value)} />
              <button className="primary" disabled={!crs} onClick={() => void upload(crsFor, crs)}>
                Use it
              </button>
            </div>
          </div>
        )}
        <p className="note">A colleague's buildings, roads or lines come later, with the map you can edit.</p>
      </Block>
      )}
      {site && (
        <SiteCardView
          study={study}
          areaWarn={config.area_warn_km2}
          tab={tab}
          dre={dre}
          drawn={drawnWords(outlines.length, dre?.overlaps?.length ?? 0)}
        />
      )}
    </>
  );
}

function SiteCardView({
  study,
  areaWarn,
  tab,
  dre,
  drawn,
}: {
  study: PageProps["study"];
  areaWarn: number;
  tab: string;
  dre: Panel | null;
  drawn: string | null;
}) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const s = study.site!.site;
  const warnings = [...new Set([...(study.site!.warnings ?? []), ...(s.warnings ?? [])])];
  const row = (label: string, v: Value<unknown>, digits?: number) =>
    [
      <>
        {label}
        {v.note && <span className="note">{plainSiteNote(v.note)}</span>}
      </>,
      <Num v={{ ...v, note: v.note ? plainSiteNote(v.note) : null }} digits={digits} />,
    ] as [ReactNode, ReactNode];
  return (
    <>
      {on("site-card") && (warnings.map((w) => (
        <div key={w} className="callout">
          {w}
        </div>
      )))}
      {on("site-card") && ((s.area_km2.value ?? 0) > areaWarn && !warnings.length && (
        <div className="callout">The area is above {areaWarn} km².</div>
      ))}
      {/* the card's long list, below its tiles until it got a sub-page of its own */}
      {on("site-details") && (
      <Block
        title="Site details"
        how="The study uses mapped administrative boundaries and the settlement type map to describe your outline. Tags show where each value came from. The area is measured on your outline."
      >
        {/* the card's rows are the tab's content: where they run past one screen they scroll in
           their own box, as a list that is the only content of its tab does */}
        <ScrollBox label="Site details">
          <div className="kvbox" data-testid="site-card">
            <KV
              rows={cardRows(s).map(([label, v, digits]) => row(label, v, digits))}
            />
            <div className="note">
              Centroid {s.centroid.lat.toFixed(5)}, {s.centroid.lon.toFixed(5)} · working CRS {s.working_crs} · outline{" "}
              {ENTRY_MODE[s.entry_mode] ?? s.entry_mode}
              {s.name ? ` · ${s.name}` : ""}
            </div>
          </div>
        </ScrollBox>
      </Block>
      )}
      {on("built-on-the-dre-atlas") && <DrePanelShown p={dre} />}
      {on("built-on-the-dre-atlas") && drawn && <p className="note" data-testid="dre-drawn">{drawn}</p>}
    </>
  );
}
