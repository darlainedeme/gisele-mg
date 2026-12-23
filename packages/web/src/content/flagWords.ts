// Context's Flags as status cards: what each flag's state means for the site, in one sentence.
// A flag or
// state not listed here shows its evidence alone. Reader mode reads "to check" as "to be
// confirmed", so no sentence here says "to check".

/** The meaning of a flag in a state, by the flag's key, then its state. */
export const FLAG_MEANING: Record<string, Record<string, string>> = {
  already_electrified: {
    no: "A mini-grid here would be first access.",
    yes: "Some homes look served already: check what a mini-grid would add.",
  },
  grid_arriving: {
    yes: "The grid may arrive: the country's arrival rule decides what happens to the mini-grid.",
    no: "No plan brings the grid here.",
    not_yet_computed: "The country's grid-arrival rules are not in the tool yet.",
  },
  grid_location_uncertain: {
    yes: "The grid's distance is a range: check the nearest line on the ground.",
    no: "The mapped and the predicted lines agree.",
  },
  protected_area: {
    yes: "Check the protected area's boundary on the ground before siting the plant.",
    no: "Nothing needs checking.",
  },
  inside_protected_area: {
    yes: "Check the protected area's boundary on the ground before siting the plant.",
    no: "Nothing needs checking.",
  },
};
