
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { DrawnAt, TariffChip, pageTariff, tariffText, useCutsDrawn, type Drawn } from "./drawnAt";
import type { MainPage } from "./pagedefs";
import type { Study } from "./study";

const CUTS = { type: "FeatureCollection", features: [] };

function study(swapped: boolean, opts: { cuts?: boolean; kind?: string } = {}): Study {
  return {
    runId: "r_1",
    swapped,
    lens: "planner",
    layers: opts.cuts === false ? {} : { "affordability/pruned": CUTS },
    blocks: {
      block3: { offer: { tariff_usd_per_kwh: { status: "computed", value: 0.1039, tag: "default", unit: "USD/kWh" } } },
      affordability: { verdict_supply: { kind: opts.kind ?? "fixed_point", tariff_usd_kwh: 0.59187 } },
    },
  } as unknown as Study;
}

const shown = (s: Study, p: MainPage, tab = "") => {
  const d = pageTariff(s, p, tab);
  return d === null ? null : d.kind === "several" ? d.words : tariffText(d);
};

describe("the tariff a page is drawn at", () => {
  it("is the offer where the demand and the first design are", () => {
    for (const p of ["demand", "productive", "network"] as const) expect(shown(study(true), p)).toBe("the offer tariff, USD 0.104/kWh");
  });

  it("is the cost-covering tariff for the supply and costs once MicroGridsPy's sizing is in, the offer's before", () => {
    expect(shown(study(true), "supply")).toBe("the cost-covering tariff, USD 0.592/kWh");
    expect(shown(study(false), "costs")).toBe("the offer tariff, USD 0.104/kWh");
    expect(shown(study(false), "business", "cash-20-years")).toBe("the cost-covering tariff, USD 0.592/kWh");
  });

  it("names the loop's other points where no price covers the cost", () => {
    expect(shown(study(true, { kind: "least_subsidy" }), "business", "closing-the-gap")).toBe("the least-subsidy tariff, USD 0.592/kWh");
  });

  it("says where a tab shows several tariffs, each named where it is shown", () => {
    expect(shown(study(true), "business", "the-verdict")).toBe("affordable, cost-covering");
    expect(shown(study(true), "business", "tariff-and-uptake")).toBe("every tariff, along the curves");
    expect(shown(study(true), "report")).toBe("named on each figure");
    expect(shown(study(true), "portfolio")).toBe("each site's affordable tariff");
  });

  it("is none where no figure depends on one, and the top bar then shows nothing", () => {
    for (const p of ["site", "context", "community", "resource", "risks", "fieldplan", "runmap", "settings"] as const) {
      expect(pageTariff(study(true), p)).toBeNull();
      expect(renderToStaticMarkup(<TariffChip study={study(true)} page={p} tab="" />)).toBe("");
    }
    expect(renderToStaticMarkup(<TariffChip study={study(true)} page="supply" tab="sizes" />)).toContain(
      "the cost-covering tariff, USD 0.592/kWh, the price that covers the cost of the system serving everyone who connects at that price",
    );
    // the chip's short form, the hover's full name: one row of the top bar over a full-screen map
    expect(renderToStaticMarkup(<TariffChip study={study(true)} page="supply" tab="sizes" />)).toContain("Tariff shown: <b>cost-covering, USD 0.592/kWh</b>");
    expect(renderToStaticMarkup(<TariffChip study={study(true)} page="demand" tab="" />)).toContain("Tariff shown: <b>offer, USD 0.104/kWh</b>");
  });
});

describe("the map's Drawn at chip", () => {
  const offer = pageTariff(study(true), "demand") as Drawn;

  it("names the tariff and the lens, and switches only to what the run holds", () => {
    const html = renderToStaticMarkup(<DrawnAt drawn={offer} lens="planner" held={["offer", "verdict"]} />);
    expect(html).toContain("Drawn at the offer tariff, <b>USD 0.104/kWh</b>, the planner&#x27;s lens");
    // the affordable tariff's buildings are not in the run: its button is there, disabled, and says why
    expect(html).toMatch(/<button type="button" class="" disabled="" aria-pressed="false" title="The run holds each building&#x27;s result at the offer only[^"]*">affordable<\/button>/);
    expect(html).toMatch(/<button type="button" class="" aria-pressed="false" title="draw the map at the cost-covering tariff">cost-covering<\/button>/);
    expect(html).toContain('<button type="button" class="on" aria-pressed="true" title="draw the map at the offer tariff">offer</button>');
  });

  it("says when the map reads a step both lenses share", () => {
    const html = renderToStaticMarkup(<DrawnAt drawn={offer} lens={null} held={["offer"]} />);
    expect(html).toContain(", on both lenses");
    expect((html.match(/disabled=""/g) ?? []).length).toBe(2);
  });
});

function Cuts({ s, page }: { s: Study; page: MainPage }) {
  const { cuts, chip } = useCutsDrawn(s, page);
  return (
    <>
      <i>{cuts ? "cuts" : "design"}</i>
      {chip}
    </>
  );
}

describe("a map of the design and the loop's cuts", () => {
  it("opens at its page's tariff, so the top bar's chip and the map's agree", () => {
    const network = renderToStaticMarkup(<Cuts s={study(true)} page="network" />);
    expect(network).toContain("<i>design</i>");
    expect(network).toContain('data-tariff="offer"');
    const business = renderToStaticMarkup(<Cuts s={study(true)} page="business" />);
    expect(business).toContain("<i>cuts</i>");
    expect(business).toContain("Drawn at the cost-covering tariff, <b>USD 0.592/kWh</b>, the planner&#x27;s lens");
  });

  it("draws the cost-covering tariff disabled, with the reason, where the run holds no cuts", () => {
    const none = renderToStaticMarkup(<Cuts s={study(true, { cuts: false })} page="business" />);
    expect(none).toContain("<i>design</i>");
    expect(none).toContain('title="The loop cuts nothing at the cost-covering tariff on this lens">cost-covering</button>');
    const never = renderToStaticMarkup(<Cuts s={study(true, { cuts: false, kind: "least_gap" })} page="network" />);
    expect(never).toContain("No price covers the cost on this lens, so there is no cost-covering tariff to draw");
  });
});
