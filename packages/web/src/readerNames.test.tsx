// Citations and a file's own headers keep their names (data-reader-keep), as the data ledger does.
import { describe, expect, it, vi } from "vitest";
import { flagList } from "./compare";
import { lookup } from "./lexicon";
import { recordWords } from "./components/SolarLine";
import { supportWords } from "./pages/businessContent";
import { plain } from "./pages/hydroReaches";
import { datasetReaderName } from "./pages/biomassReading";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

describe("the raw names a reader met, in plain words", () => {
  it("Compare names the flags a run raised by their reader names", () => {
    expect(flagList(["already_electrified", "grid_location_uncertain"])).toBe("Already electrified, grid location uncertain");
    expect(flagList([])).toBe("none");
    expect(flagList(["a_new_flag"])).toBe("a new flag");
  });

  it("Compare names a dataset by its reader name", () => {
    expect(datasetReaderName("mapspam-2020@2020-v2r2")).toBe("Crop map (2020)");
  });

  it("Closing the gap says the instruments, not their keys", () => {
    const unit = "half of the rbf alone, the buy_down in USD per kWh sold for 5 years";
    expect(supportWords(unit)).toBe("half of the payment for each connection alone, the tariff buy-down in USD per kWh sold for 5 years");
  });

  it("the solar record reads as what it is", () => {
    expect(recordWords("PVGIS-SARAH3")).toBe("satellite record");
    expect(recordWords("PVGIS-ERA5")).toBe("ERA5 record");
    expect(recordWords(null)).toBeNull();
  });

  it("the power house's warning drops the switch's key and names the river data plainly", () => {
    const w =
      "no confirmed flow: enter a natural flow or a design take, or accept the RiverATLAS figure shown with its label (hydro_accept_proxy)";
    const out = plain(w);
    expect(out).not.toMatch(/RiverATLAS|hydro_accept_proxy/);
    expect(out).toContain("accept the river flow data's figure shown with its label");
  });

  it("homesteads is the reader's own word (a Community tab is named with it), not a raw name", () => {
    expect(lookup("homesteads")).toBeNull();
    expect(lookup("gisele-homesteads")?.reader).toBe("Homes (estimated from buildings)");
  });
});
