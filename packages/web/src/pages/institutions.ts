// What an institutional compound is called on the map: block 2's kinds, a school, a health unit or
// a similar institution with the buildings that belong to it.
const INSTITUTION_KINDS: Record<string, string> = {
  school: "A school",
  health: "A health unit",
  admin: "A government office",
  religious: "A religious building",
  fuel: "A fuel station",
  warehouse: "A warehouse",
  industrial: "An industrial site",
};

export function institutionLabel(kind: string): string {
  return INSTITUTION_KINDS[kind] ?? "An institution";
}
