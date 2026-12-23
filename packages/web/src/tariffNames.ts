// One set of tariff names on every page: the offer tariff, the affordable
// tariff, the cost-covering tariff, and where no price covers the cost the least-subsidy or the
// least-gap tariff. Pure, so it tests without a browser.

/** The verdict's tariff by its kind. */
export const KIND: Record<string, string> = {
  fixed_point: "the cost-covering tariff",
  least_subsidy: "the least-subsidy tariff",
  least_gap: "the least-gap tariff",
  offer: "the offer tariff",
};

/** A server sentence (the loop's rule or message) in those names; anything else is kept. */
export function tariffWords(text: string): string {
  return text
    .replace(/\bprice and uptake never meet\b/g, "no price covers the cost")
    .replace(/\bwhere price and uptake meet\b/g, "the cost-covering tariff")
    .replace(/\bthe tariff with the smallest subsidy\b/g, "the least-subsidy tariff")
    .replace(/\bthe tariff with the least gap\b/g, "the least-gap tariff")
    .replace(/\bcost-reflective tariff\b/g, "cost-covering tariff");
}

/** A tariff's kind, or the server's rule sentence, in those names (the rule keeps its qualifier,
 * "at or below the affordable tariff"); "the business model's tariff" for anything else. */
export function tariffName(kindOrRule: unknown): string {
  if (typeof kindOrRule !== "string" || !kindOrRule.trim()) return "the business model's tariff";
  if (KIND[kindOrRule]) return KIND[kindOrRule];
  return tariffWords(kindOrRule);
}
