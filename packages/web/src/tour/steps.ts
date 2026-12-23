import type { MainPage } from "../route";
import type { PanelWidth } from "../frame";

export interface TourStep {
  id: string;
  page: MainPage;
  subpage: string;
  selector: string;
  mobile: string;
  panel: PanelWidth | "closed";
  title: string;
  copy: string;
}

const intro = '[data-tour="intro"]';
const heading = '[data-tour="page-heading"]';
const map = '[data-tour="map"]';

// The four study-flow stops precede Summary and the numbered pages.
export const TOUR_STEPS: readonly TourStep[] = [
  { id: "home", page: "home", subpage: "studies", selector: '[data-tour="start"]', mobile: '[data-tour="start"]', panel: "narrow", title: "A study you can explore", copy: "You can return to a saved study or start with a new place here. You will explore an example village without changing it." },
  { id: "find", page: "site", subpage: "pick-the-site", selector: '[data-tour="find-place"]', mobile: '[data-tour="find-place"]', panel: "narrow", title: "Find a place", copy: "You can find a place by name, address or coordinates. Your study will describe the area you choose around it." },
  { id: "draw", page: "site", subpage: "pick-the-site", selector: '[data-tour="choose-area"]', mobile: '[data-tour="choose-area"]', panel: "narrow", title: "Draw or pick the area", copy: "You can draw an outline or pick a settlement from the atlas. Your outline decides which buildings and land the study considers." },
  { id: "outline", page: "site", subpage: "site-card", selector: map, mobile: map, panel: "closed", title: "Check the outline", copy: "You can check whether the outline includes the homes you want to serve. Everything in your study starts with this boundary." },
  { id: "run", page: "site", subpage: "site-card", selector: '[data-tour="run"]', mobile: '[data-tour="run"]', panel: "narrow", title: "One place to run", copy: "Your changes wait for the Run button at the top. You are reading a finished study here, so this tour starts no run." },
  // Summary's verdict and its four answers, the page at its own Wide width.
  { id: "summary", page: "summary", subpage: "the-study-at-a-glance", selector: '[data-tour="summary"]', mobile: '[data-tour="summary"]', panel: "wide", title: "The study at a glance", copy: "You can read the main findings together in Summary. Your next pages explain the evidence behind them." },
  { id: "site", page: "site", subpage: "site-card", selector: intro, mobile: heading, panel: "narrow", title: "Know your site", copy: "You can see where the example village is, its area and the people and buildings counted here. Your site card keeps the place and its sources together." },
  { id: "context", page: "context", subpage: "country-and-region", selector: intro, mobile: heading, panel: "narrow", title: "Read the wider setting", copy: "You can compare the country and province, including electricity access and prices. These conditions shape what a project here can offer." },
  { id: "grid", page: "context", subpage: "the-grid", selector: map, mobile: map, panel: "closed", title: "Look for the grid", copy: "You can see how nearby power lines affect the case for a mini-grid. A predicted line is a reason to check on the ground, not proof that it exists." },
  { id: "community", page: "community", subpage: "homesteads-and-households", selector: intro, mobile: heading, panel: "narrow", title: "Count households", copy: "You can see how buildings shared by a family form a homestead. Your customers are households, and one homestead can hold several." },
  { id: "demand", page: "demand", subpage: "baseline", selector: intro, mobile: heading, panel: "narrow", title: "Estimate electricity use", copy: "You can read the electricity needed by households and public buildings. This demand sets the size of the plant and network." },
  { id: "day", page: "demand", subpage: "the-day-and-the-year", selector: intro, mobile: heading, panel: "narrow", title: "See when power is needed", copy: "You can compare the daily pattern in years one and five on the same scale. An evening peak needs batteries or a generator after sunset." },
  { id: "productive", page: "productive", subpage: "what-exists-today", selector: intro, mobile: heading, panel: "narrow", title: "Start with existing businesses", copy: "You can see which businesses the saved study found here. An unmapped business may still exist, so use this list to plan interviews." },
  { id: "sun", page: "resource", subpage: "sun", selector: intro, mobile: heading, panel: "narrow", title: "Check the solar resource", copy: "You can read how much electricity solar panels could produce here. The seasonal pattern helps you judge when other supply may be needed." },
  { id: "water", page: "resource", subpage: "water", selector: intro, mobile: heading, panel: "narrow", title: "Check other resources", copy: "You can inspect the water resource alongside wind and biomass on their own sub-pages. A promising estimate still needs measurements and local checks." },
  { id: "supply", page: "supply", subpage: "sizes", selector: intro, mobile: heading, panel: "narrow", title: "Match equipment to demand", copy: "You can see the equipment sizes chosen to serve the expected electricity use. The result includes the service expected by homes, businesses and public facilities." },
  { id: "week", page: "supply", subpage: "one-week-hour-by-hour", selector: intro, mobile: heading, panel: "narrow", title: "Follow one week", copy: "You can compare electricity supplied and requested hour by hour. Storage, backup generation and shortages reveal pressures an annual total can hide." },
  { id: "network", page: "network", subpage: "design", selector: map, mobile: map, panel: "closed", title: "Follow the proposed lines", copy: "You can trace the proposed routes to homes, businesses and public facilities. After the plant, these lines are often the largest cost." },
  { id: "costs", page: "costs", subpage: "capital", selector: '[data-tour="headline-figures"]', mobile: heading, panel: "narrow", title: "Read the cost breakdown", copy: "You can see which equipment and construction items account for the investment. Your later sub-pages compare benchmarks, running costs and replacements." },
  { id: "results-map", page: "model3d", subpage: "3d-model", selector: heading, mobile: heading, panel: "narrow", title: "Explore the results map", copy: "You can see the buildings, proposed lines and power house together. Seeing the route on the ground helps you plan what to check before construction." },
  { id: "business", page: "business", subpage: "the-verdict", selector: '[data-tour="finding"]', mobile: heading, panel: "wide", title: "Understand the funding gap", copy: "You can compare what electricity costs with what customers can afford. The funding gap shows where public support may be needed." },
  { id: "cash", page: "business", subpage: "cash-20-years", selector: intro, mobile: heading, panel: "narrow", title: "Follow the money over time", copy: "You can follow income and spending across the project's life. This helps you see when operating costs, repayments and replacements fall due." },
  { id: "risks", page: "risks", subpage: "the-register", selector: intro, mobile: heading, panel: "narrow", title: "Read the risks", copy: "You can review what might obstruct the project and which evidence is still missing. Missing evidence is different from low risk." },
  { id: "fieldplan", page: "fieldplan", subpage: "what-to-check-in-order", selector: intro, mobile: heading, panel: "narrow", title: "Plan the field visit", copy: "You can separate desk checks from checks that need a visit. Start with permissions, access and the uncertain inputs that most affect the result." },
  { id: "report", page: "report", subpage: "pdf", selector: '[data-tour="report-download"]', mobile: '[data-tour="report-download"]', panel: "narrow", title: "Share the study", copy: "You can download the report to share with a lender, donor or government. Your PDF keeps a fixed record of the run." },
];
