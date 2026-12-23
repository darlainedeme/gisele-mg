// Map controls live on the map: a page's layer toggles are drawn in the map's key, grouped under a
// heading per theme, never in the page's card. The page keeps their state; the map's key holds the
// slot they are drawn into, and the key collapses.

import { useEffect, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";

let slot: HTMLElement | null = null;
let groups = 0;
const listeners = new Set<() => void>();

function emit(): void {
  for (const l of listeners) l();
}

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

/** The map's key registers the element the layer groups are drawn into. */
export function setLayersSlot(el: HTMLElement | null): void {
  if (slot === el) return;
  slot = el;
  emit();
}

/** How many layer groups a page has on the map now (the key says "Layers and legend"). */
export function useLayerGroups(): number {
  return useSyncExternalStore(subscribe, () => groups, () => 0);
}

function useSlot(): HTMLElement | null {
  return useSyncExternalStore(subscribe, () => slot, () => null);
}

/** A page's layer toggles, drawn on the map under their theme's heading. */
export function OnMap({ title, children }: { title: string; children: ReactNode }) {
  const el = useSlot();
  useEffect(() => {
    groups += 1;
    emit();
    return () => {
      groups -= 1;
      emit();
    };
  }, []);
  if (!el) return null;
  return createPortal(
    <section className="maplayers-group" aria-label={title} data-testid="map-layers">
      <b>{title}</b>
      {children}
    </section>,
    el,
  );
}
