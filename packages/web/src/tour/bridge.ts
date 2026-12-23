import type { PanelWidth } from "../frame";
import type { MainPage } from "../route";
import type { Study } from "../study";

export interface TourBridge {
  begin(): Promise<void>;
  end(returnHash: string): void;
  open(): void;
  close(): void;
  setWidth(page: MainPage, subpage: string, width: PanelWidth): void;
  goToSubpage(page: MainPage, subpage: string): void;
}

// Stable callbacks also keep page effects from re-running as the overlay moves.
const nothing = () => undefined;
const noRun = async () => undefined;
const noSite = async () => null;
const noRename = async () => false;
const noUpload = async () => ({ ok: false as const, crsRequired: false as const });
const noChanges: Study["pending"] = [];

/** Pages receive a separate reference study with no editing capabilities. */
export function readOnlyStudy(study: Study): Study {
  return {
    ...study, pending: noChanges, stage: nothing, unstage: nothing, clearPending: nothing,
    runPending: noRun, rerun: noRun, createSite: noSite, applyMove: noRun, startFirst: noRun, firstRun: false,
    renameSite: noRename, uploadSite: noUpload,
    reset: nothing, follow: nothing, openRun: noRun, setLens: nothing,
  };
}

// MapLibre and deck.gl both have to finish, including a newly selected page's layers.
const maps = new WeakMap<Element, () => boolean>();
export function registerTourMap(element: Element, settled: () => boolean): () => void {
  maps.set(element, settled);
  return () => { maps.delete(element); };
}
export function tourMapSettled(element: Element): boolean {
  const scene = element.querySelector<HTMLElement>('[data-tour="map-scene"]');
  // The 3D canvas replaces the hidden 2D map, which need not render a new frame.
  return scene ? scene.dataset.loaded === "true" : (maps.get(element)?.() ?? false);
}
