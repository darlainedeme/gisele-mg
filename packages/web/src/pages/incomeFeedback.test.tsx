import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { IncomeFeedbackTable } from "./incomeFeedback";
import type { IncomeComparison } from "../types";

describe("the one-pass income sensitivity", () => {
  it.each([false, true])("shows both passes and the residual, unsettled %s", (unsettled) => {
    const c: IncomeComparison = { design_year: 5, bundle: "central", residual_share: unsettled ? 0.02 : 0.01,
      one_pass_unsettled: unsettled, by_year: [{ bundle: "central", year: 5, connections_pass1: 100,
        connections_pass2: unsettled ? 102 : 101, connections_delta: unsettled ? 2 : 1,
        take_up_pass1: 0.5, take_up_pass2: 0.51, take_up_delta: 0.01,
        residual_share: 0.02, above_one_percent: unsettled }] };
    const html = renderToStaticMarkup(<IncomeFeedbackTable comparison={c} bundle="central" />);
    expect(html.includes("one pass does not settle it")).toBe(unsettled);
    expect(html).toContain("Connections, pass 1");
    expect(html).toContain("Take-up, pass 2");
    expect(html).toContain("Residual");
  });
});
