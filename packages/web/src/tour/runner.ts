import { driver, type PopoverDOM } from "driver.js";
import "driver.js/dist/driver.css";
import "./tour.css";
import { tourMapSettled, type TourBridge } from "./bridge";
import { markDone, readProgress, saveProgress, setTourReadOnly, type Progress } from "./state";
import { TOUR_STEPS, type TourStep } from "./steps";

const pause = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms));
const frame = () => new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));

export function stepCount(index: number, skipped: number[], total = TOUR_STEPS.length): string {
  const missing = new Set(skipped);
  return `Step ${index + 1 - [...missing].filter((n) => n <= index).length} of ${total - missing.size}`;
}

// The route commit and a visible target have 3 s, or the step is skipped. A map step whose map
// shows in time may take longer to settle, its tiles and layers drawn on a slow phone or a busy
// browser: it waits up to 10 s in all, Next busy meanwhile, so a step is never skipped for a map
// that is merely slow.
export const SHOW_MS = 3000;
export const MAP_SETTLE_MS = 10_000;

/** Route commit and a visible target within 3 s, then the map and its layers within 10 s. */
export async function waitForTarget(step: TourStep, cancelled: () => boolean): Promise<HTMLElement | null> {
  const start = performance.now();
  let end = start + SHOW_MS;
  while (!cancelled()) {
    const panel = document.querySelector<HTMLElement>('[data-tour="page-panel"]');
    const selector = matchMedia("(max-width: 639px)").matches ? step.mobile : step.selector;
    const target = document.querySelector<HTMLElement>(selector);
    if (panel?.dataset.page === step.page && panel.dataset.tab === step.subpage && panel.dataset.tourReady !== "false" && target) {
      const rect = target.getBoundingClientRect();
      const shown = rect.width > 0 && rect.height > 0 && getComputedStyle(target).visibility !== "hidden";
      const mapReady = target.dataset.tour !== "map" || tourMapSettled(target);
      if (shown && mapReady) return target;
      // the map is there in time and only settling: give it the map's own allowance
      if (shown) end = Math.max(end, start + MAP_SETTLE_MS);
    }
    // Check the committed DOM once when the timer wakes, even if a long paint
    // delayed that callback. A missing target still has the same 3 s deadline.
    if (performance.now() >= end) break;
    await pause(Math.min(50, end - performance.now()));
  }
  return null;
}

export async function startTour(
  bridge: TourBridge,
  options: { automatic: boolean; resume: boolean; onEnd(): void },
): Promise<() => void> {
  const originalFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const originalHook = originalFocus?.dataset.tour;
  const progress: Progress = (options.resume && readProgress()) || {
    index: 0, skipped: [], automatic: options.automatic, skipAsked: false,
    returnHash: window.location.hash.startsWith("#/") ? window.location.hash : "#/home/studies",
  };
  let ended = false;
  let loading = false;
  let confirming = false;
  let current: HTMLElement | null = null;
  let popover: PopoverDOM | undefined;
  let generation = 0;
  let refreshFrame = 0;
  let observed: ResizeObserver | undefined;
  const app = document.querySelector<HTMLElement>(".app");
  const wasInert = app?.inert ?? false;
  const overlay = driver({
    animate: !matchMedia("(prefers-reduced-motion: reduce)").matches,
    smoothScroll: false, allowKeyboardControl: false, disableActiveInteraction: true,
    stagePadding: 6, stageRadius: 4, overlayOpacity: 0.6,
    popoverClass: "gisele-tour", showButtons: ["previous", "next", "close"],
    onNextClick: () => { if (confirming) { confirming = false; render(); } else void move(1); },
    onPrevClick: () => { void move(-1); },
    onCloseClick: () => finish(), onDestroyStarted: () => finish(),
    onPopoverRender: (dom) => {
      popover = dom;
      dom.wrapper.dataset.tourStep = TOUR_STEPS[progress.index].id;
      dom.wrapper.setAttribute("role", "dialog");
      dom.wrapper.setAttribute("aria-modal", "true");
      dom.title.id = "gisele-tour-title";
      dom.wrapper.setAttribute("aria-labelledby", dom.title.id);
      dom.description.id = "gisele-tour-description";
      dom.wrapper.setAttribute("aria-describedby", dom.description.id);
      dom.progress.setAttribute("aria-live", "polite");
      dom.progress.setAttribute("aria-atomic", "true");
      dom.progress.textContent = stepCount(progress.index, progress.skipped);
      dom.progress.style.display = "block";
      dom.closeButton.setAttribute("aria-label", "Close tour");
      dom.previousButton.style.display = !progress.index || confirming ? "none" : "";
      const skip = document.createElement("button");
      skip.type = "button";
      skip.className = "tour-skip";
      skip.textContent = "Skip tour";
      skip.addEventListener("click", () => {
        if (progress.automatic && !progress.skipAsked) {
          progress.skipAsked = true;
          saveProgress(progress);
          confirming = true;
          render();
        } else finish();
      });
      dom.footer.prepend(skip);
      requestAnimationFrame(() => { if (!ended && dom.wrapper.isConnected) dom.nextButton.focus({ preventScroll: true }); });
    },
  });

  function finish(done = true) {
    if (ended) return;
    ended = true;
    generation++;
    observed?.disconnect();
    cancelAnimationFrame(refreshFrame);
    window.removeEventListener("keydown", keys, true);
    window.removeEventListener("resize", refresh);
    document.removeEventListener("scroll", refresh, true);
    document.removeEventListener("scrollend", refresh, true);
    window.removeEventListener("gisele:map-settled", refresh);
    window.visualViewport?.removeEventListener("resize", refresh);
    window.visualViewport?.removeEventListener("scroll", refresh);
    overlay.destroy();
    if (app) app.inert = wasInert;
    document.body.classList.remove("tour-active");
    setTourReadOnly(false);
    saveProgress(null);
    if (done) markDone();
    bridge.end(progress.returnHash);
    options.onEnd();
    void frame().then(frame).then(() => {
      const fallback = originalHook ? document.querySelector<HTMLElement>(`[data-tour="${originalHook}"]`) : null;
      const focus = originalFocus?.isConnected ? originalFocus : fallback ?? document.getElementById("panel");
      focus?.focus({ preventScroll: true });
    });
  }

  function refresh() {
    cancelAnimationFrame(refreshFrame);
    refreshFrame = requestAnimationFrame(() => {
      if (ended || loading || !current) return;
      const step = TOUR_STEPS[progress.index];
      const selector = matchMedia("(max-width: 639px)").matches ? step.mobile : step.selector;
      if (!current.isConnected || document.querySelector(selector) !== current) void show(progress.index, 1);
      else overlay.refresh();
    });
  }

  function keys(event: KeyboardEvent) {
    if (ended) return;
    const key = event.key;
    if (key === "Escape") { event.preventDefault(); event.stopImmediatePropagation(); finish(); return; }
    if (key === "Tab" && popover) {
      const buttons = [...popover.wrapper.querySelectorAll<HTMLButtonElement>("button")].filter((b) => !b.disabled && !b.hidden && b.getClientRects().length);
      const i = buttons.indexOf(document.activeElement as HTMLButtonElement);
      event.preventDefault();
      buttons[(i + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length]?.focus();
    } else if (key === "ArrowRight" || key === "ArrowLeft" || (key === "Enter" && !(event.target instanceof HTMLButtonElement))) {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (!confirming) void move(key === "ArrowLeft" ? -1 : 1);
    }
  }

  function busy(value: boolean) {
    loading = value;
    if (value) observed?.disconnect();
    if (popover) {
      popover.nextButton.disabled = value;
      popover.previousButton.disabled = value;
      popover.nextButton.setAttribute("aria-busy", String(value));
      popover.nextButton.textContent = value ? "Loading…" : "Next";
    }
  }

  function render() {
    if (!current || ended) return;
    const step = TOUR_STEPS[progress.index];
    overlay.highlight({ element: current, popover: {
      showButtons: ["previous", "next", "close"], showProgress: true,
      title: step.title,
      description: confirming ? "It takes about four minutes and shows where everything is." : step.copy,
      nextBtnText: confirming ? "Continue tour" : progress.index === TOUR_STEPS.length - 1 ? "Finish" : "Next",
      prevBtnText: "Previous", side: step.panel === "closed" ? "over" : "left", align: "center",
    } });
    observed?.disconnect();
    observed = new ResizeObserver(refresh);
    observed.observe(current);
    refresh();
  }

  async function show(index: number, direction: number) {
    const ticket = ++generation;
    busy(true);
    while (!ended && ticket === generation && index >= 0 && index < TOUR_STEPS.length) {
      const step = TOUR_STEPS[index];
      progress.index = index;
      saveProgress(progress); // the intent is durable before the router moves
      bridge.goToSubpage(step.page, step.subpage);
      if (step.panel === "closed") bridge.close();
      else { bridge.open(); bridge.setWidth(step.page, step.subpage, step.panel); }
      const target = await waitForTarget(step, () => ended || ticket !== generation);
      if (ended || ticket !== generation) return;
      if (!target) {
        if (!progress.skipped.includes(index)) progress.skipped.push(index);
        index += direction;
        continue;
      }
      progress.skipped = progress.skipped.filter((n) => n !== index);
      current = target;
      target.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
      if (ended || ticket !== generation) return;
      saveProgress(progress);
      busy(false);
      render();
      return;
    }
    if (!ended) finish();
  }

  async function move(direction: number) {
    if (loading || ended) return;
    let next = progress.index + direction;
    while (progress.skipped.includes(next)) next += direction;
    if (next < 0) return;
    await show(next, direction);
  }

  setTourReadOnly(true);
  if (app) app.inert = true;
  document.body.classList.add("tour-active");
  window.addEventListener("keydown", keys, true);
  window.addEventListener("resize", refresh);
  document.addEventListener("scroll", refresh, true);
  document.addEventListener("scrollend", refresh, true);
  window.addEventListener("gisele:map-settled", refresh);
  window.visualViewport?.addEventListener("resize", refresh);
  window.visualViewport?.addEventListener("scroll", refresh);
  try {
    saveProgress(progress);
    await bridge.begin();
    if (!ended) await show(progress.index, 1);
  } catch (error) {
    if (!ended) { finish(false); throw error; }
  }
  return () => finish(false);
}
