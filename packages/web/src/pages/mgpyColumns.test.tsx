import { describe, expect, it } from "vitest";
import { columnWords } from "./mgpyColumns";

// the sizing tables' heads: a named column reads its label, and one not named keeps its key,
// made readable, with its unit written as units are written
describe("Supply's sizing table heads", () => {
  it("names the biomass column with its unit", () => {
    expect(columnWords("biomass_kwh")).toBe("Biomass, kWh");
  });
  it("keeps every named column's label", () => {
    expect(columnWords("pv_kwp")).toBe("PV, kWp");
    expect(columnWords("fuel_l")).toBe("Diesel, litres");
  });
  it("writes a unit for a column it doesn't name", () => {
    expect(columnWords("wind_kwh")).toBe("Wind, kWh");
    expect(columnWords("hydro_kw")).toBe("Hydro, kW");
    expect(columnWords("opex_usd")).toBe("Opex, USD");
    expect(columnWords("lpg_kg")).toBe("Lpg, kg");
    expect(columnWords("loss_of_load")).toBe("Loss of load");
  });
});
