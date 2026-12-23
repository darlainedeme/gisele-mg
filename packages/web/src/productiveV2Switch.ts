// The switch "Productive use v2 (preview)" on the productive page: off by default, kept per viewer
// in the browser. With it off nothing of v2 is fetched.

export const V2_KEY = "gisele.productiveV2";

type Store = Pick<Storage, "getItem"> | null | undefined;

function browserStorage(): Store {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null; // a private window or blocked site data: the switch reads as off
  }
}

/** Whether the viewer turned the preview on: off unless they did, and off when the
 * browser keeps no storage. */
export function v2SwitchOn(store: Store = browserStorage()): boolean {
  try {
    return store?.getItem(V2_KEY) === "on";
  } catch {
    return false;
  }
}
