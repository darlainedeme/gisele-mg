import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { GrantLedgers, InstrumentLoanTable } from "./pages/GrantLedgers";
import { SWITCHES, rerunsOf, type OptContext, type WiredSwitch } from "./options";
import fixture from "./fixtures/graph.json";
import type { GraphExport } from "./types";

const context: OptContext = { params: {}, value: () => undefined };

describe("the grant and loan ledgers", () => {
  it("adds no markup to default or previously saved runs", () => {
    expect(renderToStaticMarkup(<GrantLedgers />)).toBe("");
  });
  it("shows missing contract inputs without displaying a receipt", () => {
    const html = renderToStaticMarkup(<GrantLedgers scenario={{ scenario: "rbf", status: "not_computed", message: "Not computed: ws07.grant_rate" }} />);
    expect(html).toContain("Not computed: ws07.grant_rate");
    expect(html).not.toContain('data-testid="grant-receipts"');
  });
  it("shows receipts by year and the additional loan book", () => {
    const html = renderToStaticMarkup(<GrantLedgers scenario={{ scenario: "rbf", status: "computed", message: "Dated receipts enter grants once.", grant_receipt_by_year: [0, 40000, 10000], loan_book: { draw: [10000, 0, 0], interest: [0, 1000, 0], principal: [0, 10000, 0], balance: [10000, 0, 0], fee: [0, 0, 0] } }} />);
    expect(html).toContain("year 1: 40,000; year 2: 10,000");
    const table = renderToStaticMarkup(<InstrumentLoanTable loan={{ draw: [10000, 0], interest: [0, 1000], principal: [0, 10000], balance: [10000, 0], fee: [0, 0] }} />);
    expect(table).toContain('data-testid="instrument-loan-book"');
    expect(table).toContain("10,000");
  });
  it("is wired in Money, defaults to none and reruns from block 9", () => {
    const sw = SWITCHES.find((s) => s.id === "instrument-scenario") as WiredSwitch;
    expect(sw.state).toBe("wired");
    expect(sw.group).toBe("money");
    expect(sw.read(context)).toBe("none");
    expect(sw.apply("rbf", context)).toEqual({ assumptions: { "ws07.instrument_scenario": "rbf" } });
    expect(sw.apply("none", { ...context, params: { assumptions: { "ws07.instrument_scenario": "rbf", "ws07.loan_amount": 0 } } })).toEqual({ assumptions: { "ws07.loan_amount": 0 } });
    const steps = rerunsOf(fixture.graph as unknown as GraphExport, sw.keys);
    expect(steps).toContain("block9");
    expect(steps).not.toContain("block8");
    expect(sw.source?.full).toContain("Dated contract receipts counted once");
  });
});
