# Methods

One page per step of a study, in the order the app shows them. Each page says
what the step answers, what it reads, how it works it out, where it is weak and
which code does it.

| | Step | Page |
|---:|---|---|
| 1 | Site | [01-site.md](01-site.md) |
| 2 | Context | [02-context.md](02-context.md) |
| 3 | Community | [03-community.md](03-community.md) |
| 4 | Demand | [04-demand.md](04-demand.md) |
| 5 | Productive use | [05-productive-use.md](05-productive-use.md) |
| 6 | Site and resource | [06-site-and-resource.md](06-site-and-resource.md) |
| 7 | Supply | [07-supply.md](07-supply.md) |
| 8 | Network | [08-network.md](08-network.md) |
| 9 | Costs | [09-costs.md](09-costs.md) |
| 10 | Results map | [10-results-map.md](10-results-map.md) |
| 11 | Business model | [11-business-model.md](11-business-model.md) |
| 12 | Risks | [12-risks.md](12-risks.md) |
| 13 | Field plan | [13-field-plan.md](13-field-plan.md) |
| 14 | Report | [14-report.md](14-report.md) |

## Steps and blocks

The code numbers its modules from 0, and a few pages of the app read two of
them. `block6.max_unserved_share` in the parameter list is therefore a setting
of the Supply page.

| Block | Page |
|---|---|
| `block0` | Site |
| `block1` | Context |
| `block2` | Community |
| `block3` | Demand |
| `block4` | Productive use |
| `block5` | Site and resource |
| `block6`, `mgpy` | Supply |
| `block7` | Network |
| `block8` | Costs |
| `block9`, `finance`, `loop` | Business model |
| `block10` | Risks |
| `block11` | Field plan |

The report and the results map have no block of their own. They draw what the
others stored. The risk register, the field plan and the report are not steps of
a run. They are built from the stored results when a page asks for them.

## Tags

Every number a study shows has one of these tags.

| Tag | Meaning |
|---|---|
| measured (M) | read or computed from a measurement or an official count for this place |
| proxy (P) | estimated from a public dataset or from another place |
| default (D) | assumed, the same everywhere until someone gives a better value |
| user (U) | entered by the person running the study |
| reference (R) | taken from a published figure for another country or programme. Most are shown for comparison only. A few cost lines priced from such a figure carry the tag too |

A default can be sourced, waiting for its source to be checked, or a plain
placeholder. [../parameters.md](../parameters.md) says which, for each one.

## Two views

Steps 7 to 11 run twice, once for a planner and once for an investor. The
planner's view discounts at a social rate and leaves out taxes and duties. The
investor's view discounts at a cost of capital and pays them. The place and its
people are the same in both.
