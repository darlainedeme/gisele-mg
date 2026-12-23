// Supply's sizing tables (Mgpy.tsx): each column's head in plain words, with its unit. Kept apart
// from the page, so a test can read it without the map.

/** A key made readable, as the shared `human` does: underscores as spaces, the first letter up. */
function readable(key: string): string {
  const s = key.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// each table's columns in plain words, with their units: a column not named here keeps
// its key, made readable
export const COLUMN_LABEL: Record<string, string> = {
  step: "Step",
  from_year: "From year",
  to_year: "To year",
  pv_kwp: "PV, kWp",
  battery_kwh: "Battery, kWh",
  genset_kw: "Generator, kW",
  capex_added_usd: "Capital added, USD",
  year: "Year",
  month: "Month",
  demand_kwh: "Demand, kWh",
  pv_kwh: "PV, kWh",
  pv_used_kwh: "PV used, kWh",
  genset_kwh: "Generator, kWh",
  battery_discharge_kwh: "Battery out, kWh",
  battery_charge_kwh: "Battery in, kWh",
  discharge_kwh: "Battery out, kWh",
  charge_kwh: "Battery in, kWh",
  unserved_kwh: "Unserved, kWh",
  unserved_share: "Unserved share",
  curtailed_kwh: "Curtailed, kWh",
  fuel_l: "Diesel, litres",
  co2_kg: "CO2, kg",
  battery_cycles: "Battery cycles",
  biomass_kwh: "Biomass, kWh",
};

// a column not named above keeps its key, made readable, with its unit written as the named ones
// write theirs ("Wind, kWh", never "Wind kwh")
const UNIT_SUFFIX: [RegExp, string][] = [
  [/_kwh$/, ", kWh"],
  [/_kwp$/, ", kWp"],
  [/_kw$/, ", kW"],
  [/_usd$/, ", USD"],
  [/_kg$/, ", kg"],
  [/_l$/, ", litres"],
];

export function columnWords(c: string): string {
  if (COLUMN_LABEL[c]) return COLUMN_LABEL[c];
  for (const [re, unit] of UNIT_SUFFIX) if (re.test(c)) return readable(c.replace(re, "")) + unit;
  return readable(c);
}
