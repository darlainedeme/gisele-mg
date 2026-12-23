// The Results map's stored layers: every vector layer the run stored under the lens shown, with its
// file and the step that wrote it.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { ofRun } from "../fixtures/example";
import { RESULT_LAYERS } from "./resultsMap";
import { DRAWS, FileLinks, fileHover, filesOf, notDrawn, plainKey, unreadWords, versionWords, type StoredLayers } from "./storedLayers";

vi.mock("../api", () => ({ api: {} }));

const planner = ofRun<StoredLayers>("/layers?lens=planner");
const investor = ofRun<StoredLayers>("/layers?lens=investor");
// the release view leaves out every layer that places a building, a meter, a load or a drop
const release: StoredLayers = { ...planner, layers: planner.layers.filter((l) => !/buildings|meters|homesteads|block4\/loads|\/drops$/.test(l.id)) };

describe("the run's stored layers on the Results map", () => {
  it("names only layers the map draws", () => {
    const ids = new Set(RESULT_LAYERS.map((d) => d.id));
    expect(Object.keys(DRAWS).filter((id) => !ids.has(id))).toEqual([]);
  });

  it("finds each drawn layer's files under the lens shown", () => {
    expect(filesOf(planner, "lv").map((l) => l.id)).toEqual(["block7@planner/backbone"]);
    expect(filesOf(investor, "lv").map((l) => l.id)).toEqual(["block7@investor/backbone"]);
    expect(filesOf(planner, "facilities").map((l) => l.id)).toEqual(["block2/facilities", "block2/institutions"]);
    // the pick's plot where the run made one, as the map draws it
    expect(filesOf(planner, "powerhouse").map((l) => l.id)).toEqual(["block5_pick/points"]);
    expect(filesOf(planner, "site")).toEqual([]);
    expect(filesOf(null, "lv")).toEqual([]);
    expect(plainKey(planner.layers.find((l) => l.id === "block7@planner/drops")!)).toBe("block7/drops");
  });

  it("lists apart every stored layer no drawing reads, so the page names all 24", () => {
    const apart = notDrawn(planner, Object.keys(DRAWS));
    // the siting's points, where the map draws the power house on the pick's plot, and the kept
    // design, stored beside the network the map draws
    expect(apart.map((l) => l.id)).toEqual([
      "block5/points",
      "block7_chosen@planner/backbone",
      "block7_chosen@planner/drops",
      "block7_chosen@planner/power_house",
      "block7_chosen@planner/unreachable",
    ]);
    const drawn = new Set(Object.keys(DRAWS).flatMap((id) => filesOf(planner, id)).map((l) => l.id));
    expect(drawn.size + apart.length).toBe(planner.layers.length);
    expect(planner.layers).toHaveLength(24);
  });

  it("offers no file the release view does not list: no building, meter, load or drop", () => {
    for (const id of ["buildings", "meters", "homesteads", "productive", "drops"]) expect(filesOf(release, id)).toEqual([]);
    expect(filesOf(release, "roads").map((l) => l.id)).toEqual(["block2/roads"]);
    expect(notDrawn(release, Object.keys(DRAWS)).map((l) => l.id)).toEqual([
      "block5/points",
      "block7_chosen@planner/backbone",
      "block7_chosen@planner/power_house",
      "block7_chosen@planner/unreachable",
    ]);
  });

  it("says what a file is by the step's reader name and version, never its code", () => {
    const backbone = filesOf(planner, "lv")[0];
    expect(fileHover(backbone)).toBe("As the run stored it: GeoJSON in WGS84 degrees, written by Network (planner), version 55.");
    expect(versionWords("block7/36")).toBe("version 36");
    expect(versionWords(null)).toBeNull();
    const one = renderToStaticMarkup(<FileLinks files={[backbone]} />);
    expect(one).toContain(`href="${backbone.url}"`);
    expect(one).toContain(">GeoJSON</a>");
    expect(one).toContain('download="block7_planner_backbone.geojson"');
    const two = renderToStaticMarkup(<FileLinks files={filesOf(planner, "facilities")} />);
    expect(two).toContain(">facilities</a></span><span>, <a");
    expect(two).toContain(">institutions</a>");
    expect(renderToStaticMarkup(<FileLinks files={[]} />)).toBe("");
  });

  it("names the steps whose list of layers could not be read", () => {
    expect(unreadWords(planner)).toBeNull();
    expect(unreadWords({ ...planner, unread_indexes: ["block7@planner"] })).toBe(
      "The list of layers of Network (planner) could not be read, so its layers may be missing here.",
    );
    expect(unreadWords({ ...planner, unread_indexes: ["block1", "grid_route"] })).toBe(
      "The list of layers of Context and The route to the grid could not be read, so their layers may be missing here.",
    );
  });
});
