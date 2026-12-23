import type { PageProps } from "../App";
import type { FC } from "../types";
import { Num, TagChip } from "../components/Num";
import { RiverSplitBanner } from "../components/RiverSplit";
import { Planned } from "../components/Planned";
import { AllOutputs, Block, Callout, Headline, InFull, KV, Pager, ScrollBox, Tile } from "../components/ui";
import { useState } from "react";
import { InPlaceOpts } from "../components/InPlaceOpts";
import { offerDrawn } from "../drawnAt";
import { at, num, str, usd, val, powerHouse, type Rec } from "./common";
import { feederColour } from "./networkColours";
import { hex } from "./legends";
import { feederDrop, feederLosses, motorLine, protectionLine, voltageLine } from "./networkChecks";
import { hasRoute, motorMapWords, optionName, optionsSentence, routeWords, withReasons, type AlternativesAnswer, type MotorsAnswer } from "./networkFields";
import { adjustedCheck, adjustedQuantities, billName, cableName, lvReachExplanation, networkCount, networkNumber as fmt, networkSizing, noDesignLine } from "./networkDisplay";
import "./network.css";

function Pending({ id, text }: { id: string; text: string }) {
  return <Planned box={{ id, page: "network", tabs: [], milestone: "More detail", text }} />;
}

/** What the page read for Checks and LV or MV, and the option whose route the map draws. */
export interface NetworkFieldsProps {
  motors?: MotorsAnswer | null;
  motorsDrawn?: number;
  alternatives?: AlternativesAnswer | null;
  option?: string | null;
  onOption?: (id: string | null) => void;
  // the option's route: undefined while it is read, null where the run stores none
  route?: FC | null | undefined;
}

// the feeders on show at once
export const FEEDERS_SHOWN = 8;

export function NetworkResults({ study, tab, go, motors: motorAnswer = null, motorsDrawn = 0, alternatives = null, option = null, onOption, route }: Pick<PageProps, "study" | "tab" | "go"> & NetworkFieldsProps) {
  const b = study.blocks.block7 as Rec;
  const cap = study.blocks.block7_connect as Rec | undefined;
  const plots = study.blocks.block7_plots as Rec | undefined;
  const el = (at(b, "electrical") ?? {}) as Rec;
  const mv = (at(b, "mv_option") ?? {}) as Rec;
  const cmp = (at(mv, "comparison") ?? {}) as Rec;
  const feeders = (at(b, "feeders") ?? []) as Rec[];
  // eight feeders at a time, Previous and Next under the table (no table scrolls inside a card)
  const [fromFeeder, setFromFeeder] = useState(0);
  // each motor's recorded reason, where block 7 recorded one, in place of the general advice
  const motors = withReasons(((at(el, "motor_starting", "rows") ?? []) as Rec[]).map(motorLine), motorAnswer);
  const notChecked = motors.filter((m) => m.verdict === "Not checked" && !m.fix.startsWith("Left out of the design")).length;
  const optionsSaid = optionsSentence(alternatives);
  const drawable = (alternatives?.options ?? []).filter(hasRoute);
  const sizing = networkSizing(b, offerDrawn(study)?.tariff ?? null);
  const pruned = at(study.blocks.affordability, "fixed_point", "network", "pruned") as Rec | undefined;
  const vLine = voltageLine(at(el, "voltage_check") as Rec | undefined);
  const limitT = num(el, "thermal_limit");
  const tolerance = num(el, "voltage_check", "country_tolerance");
  const bill = (at(b, "bill") ?? {}) as Rec;
  const cable = (at(b, "cable_m") ?? {}) as Rec;
  const mvCable = (at(b, "mv_cable_m") ?? {}) as Rec;
  const mvChosen = str(mv, "chosen") === "mv_lv";
  const horizon = at(el, "horizon") as Rec | undefined;
  const ph = powerHouse(study);
  const rec = at(plots, "recommended_plot") as Rec | undefined;
  const computed = str(b, "status") === "computed";
  const reachExplanation = lvReachExplanation(b);

  return <div className="network-page">
    {tab === "design" && <>
      <div data-testid="network-sizing">
        {sizing ? <p className="note">Routing inputs are for year {fmt(num(b, "connected_set", "design_year"))}. Meter quantities count connections actually reached.</p> : <Pending id="network-sizing" text="The households, businesses and public facilities used to size this network will appear here. This saved run does not record all three counts." />}
      </div>
      <RiverSplitBanner study={study} />
      {str(b, "status") === "computed" ? <Headline tiles={<>
        <Tile label="Service drops" v={val(b, "bill", "service_drops")} />
        <Tile label="LV feeders" value={num(b, "feeders_chosen")} tag="default" sub={mvChosen ? "From pole transformers" : "From the power house"} />
        <Tile label="Meters, central estimate" value={num(b, "connected_set", "meters_p50")} tag="default" />
      </>} /> : <Callout>{noDesignLine(b)}</Callout>}
      {computed && <Block title="Who is connected">
        <p>{fmt(num(b, "lengths", "cable_total_m"))} m of low-voltage (LV) cable reach the customers. Route length counts each shared path once; cable length counts every circuit along it. {mvChosen ? `${fmt(num(b, "lengths", "mv_route_m"))} m of dashed medium-voltage (MV) line link the transformers.` : "Solid coloured feeders start at the power house; thin drops reach buildings."}</p>
        <p className="note">A building without a drop may share a meter, fall outside expected take-up, be beyond the route or exceed the cost cap. Point at it for the recorded reason.</p>
        {cap && <p className="note">{str(cap, "status") === "computed" ? <>The cap is <Num v={val(cap, "cap_usd")} /> per connection: {networkCount(num(cap, "counts", "buildings"))} buildings and {networkCount(num(cap, "counts", "meters_p50"))} central-estimate meters are left out ({networkCount(num(cap, "counts", "expected_connections"))} expected connections).</> : str(cap, "status") === "off" ? "The connection cost cap is off in this run." : "No completed cost-cap result was recorded."}</p>}
      </Block>}
      {pruned && <Block title="At the adjusted tariff">
        <p className="note">On the same route, {adjustedQuantities(pruned)}. {adjustedCheck(pruned)}</p>
      </Block>}
    </>}

    {tab === "feeders" && <>
      <Headline>{feeders.length ? `${feeders.length} feeders carry the network's loads. Check the voltage drop and loading before accepting a route.` : "No feeder results were recorded for this design."}</Headline>
      <p className="note">Designed length covers potential customers. Loading, peak and losses use the central connection estimate; voltage drop uses the future design load. Power factor describes how effectively electrical capacity is used. Values are modelled, not field measurements.</p>
      {horizon && <p className="note">Future-load check: {str(horizon, "status") ?? "not recorded"}, {fmt(num(horizon, "meters"))} meters; lowest voltage {fmt(num(horizon, "v_min_pu"), 3)} pu. Cable upgrades cost {usd(num(b, "growth", "extra_cost_usd"), 0)} above the central-estimate design.</p>}
      {feeders.length > 0 && <ScrollBox label="Feeder results"><table className="t network-table" data-testid="feeders">
        <caption><TagChip tag="default" /> Feeder results. Length in metres, power in kW and breaker current in A.</caption>
        <thead><tr><th>Feeder</th><th>Length and customers</th><th>Peak and breaker</th><th>Loading and losses</th><th>Voltage drop and power factor</th></tr></thead>
        <tbody>{feeders.slice(fromFeeder, fromFeeder + FEEDERS_SHOWN).map((f) => {
          const drop = feederDrop(f, tolerance);
          const load = num(f, "max_loading");
          return <tr key={String(f.feeder)}>
            <th scope="row"><span className="sw" style={{ background: hex(feederColour(Number(f.feeder))) }} />{Number(f.feeder) + 1}{f.transformer != null && <small>Transformer {Number(f.transformer) + 1}</small>}</th>
            <td data-label="Length and customers">{fmt(num(f, "length_m"))} m<small>{fmt(num(f, "customers"))} customers</small></td>
            <td data-label="Peak and breaker">{fmt(num(f, "coincident_peak_kw"), 1)} kW<small>{f.breaker_a === null ? "No breaker fits" : `${fmt(num(f, "breaker_a"))} A breaker`}</small></td>
            <td data-label="Loading and losses" className={load !== null && limitT !== null && load > limitT ? "bad" : undefined}>{load === null ? "Not recorded" : `${fmt(load * 100)}% loaded`}<small>{feederLosses(f)} losses</small></td>
            <td data-label="Voltage drop and power factor" className={drop.bad ? "bad" : undefined}>{drop.text} drop{drop.bad && " (over limit)"}<small>{fmt(num(f, "power_factor"), 2)} power factor</small>
              <small>{Object.entries((f.conductors_m ?? {}) as Record<string, number>).map(([k, m]) => `${cableName(k)}: ${fmt(m)} m`).join("; ")}</small>
            </td>
          </tr>;
        })}</tbody>
      </table><Pager at={fromFeeder} size={FEEDERS_SHOWN} total={feeders.length} set={setFromFeeder} label="The feeders, eight at a time" /></ScrollBox>}
    </>}

    {tab === "checks" && <>
      <Headline>{vLine ?? "The saved run has no country voltage-tolerance result. Check the available motor results below."}</Headline>
      <p className="note">Motor starts briefly draw more power than normal operation. A proposed starter or drive can reduce the voltage dip. Proposed fixes are not included in the project costs. Thresholds can be reviewed in Assumptions.</p>
      <div className="tiles"><Tile label="Lowest voltage, central load" value={num(el, "v_min_pu")} unit="pu" tag="default" digits={3} /><Tile label="Highest loading, central load" value={num(el, "max_loading")} unit="share" tag="default" /></div>
      {motors.length ? <table className="t network-table network-motors" data-testid="motors">
        <caption><TagChip tag="default" /> Motor starting checks. A missing connection is not an electrical failure.{motorsDrawn > 0 && <span data-testid="motor-map"> {motorMapWords(motorAnswer, motorsDrawn)}</span>}</caption>
        <thead><tr><th>Motor and connection</th><th>Direct start</th><th>Result and proposed fix</th></tr></thead>
        <tbody>{motors.map((m) => <tr key={m.key}>
          <th scope="row">{m.what}<small>{m.where}</small></th>
          <td data-label="Direct start">{m.dol}</td>
          <td data-label="Result and proposed fix" className={m.bad ? "bad" : undefined}>{m.verdict}<small>{m.fix}</small></td>
        </tr>)}</tbody>
      </table> : <p>No motor starting results are recorded in this run.</p>}
      {protectionLine(at(b, "protection") as Rec | undefined) && <p className="note" data-testid="protection"><b>Protection.</b> {protectionLine(at(b, "protection") as Rec | undefined)}</p>}
      {num(el, "motor_starting", "surge_kva") !== null && <p className="note">The {fmt(num(el, "motor_starting", "inverter_kw"), 1)} kW inverter can supply {fmt(num(el, "motor_starting", "surge_kva"))} kVA briefly during a motor start.</p>}
      {notChecked > 0 && <Pending id="network-motor-reasons" text={`${notChecked} motor${notChecked === 1 ? " has" : "s have"} no connection on the routed network, so the start was not checked. The reason for each missing connection will appear here when recorded; this run does not identify it.`} />}
      {motorsDrawn === 0 && <p className="note" data-testid="motor-map">{motorMapWords(motorAnswer, motorsDrawn)}</p>}
    </>}

    {tab === "meters-poles-and-phases" && <>
      <Block title="Equipment in the saved design">
        <p className="note">Meters are connections actually reached. Single-phase and three-phase quantities describe the equipment bill; they do not identify each building's phase.</p>
        <table className="t network-bill" data-testid="network-equipment">
          <caption>Meter, pole and transformer quantities</caption>
          <thead><tr><th>Item</th><th className="n">Quantity</th></tr></thead>
          <tbody>{Object.entries(bill).filter(([key]) => /^(meters_|poles_|mv_poles|transformer_)/.test(key)).map(([key, value]) => <tr key={key}>
            <th scope="row">{billName(key)}</th><td className="n"><Num v={val(value)} /></td>
          </tr>)}</tbody>
        </table>
        {!Object.keys(bill).length && <p>The equipment bill is not recorded in this run.</p>}
      </Block>
      <Pending id="network-equipment-map" text="Individual pole positions and the phase assigned to each connection will appear on the map when the saved design records them. The map currently shows service drops and recorded transformers." />
    </>}

    {tab === "bill-of-quantities" && <>
      <Headline>The cable and equipment this design needs, ready to check against supplier quantities.</Headline>
      <p className="note">Cable is counted per circuit; route length counts the shared path. These can differ where feeders follow the same road. Quantities use the saved design, before the affordability adjustment.</p>
      {!Object.keys(cable).length && <Pending id="network-cable" text="Cable lengths by conductor will appear in this table when the saved run records them." />}
      <ScrollBox label="Bill of quantities"><table className="t network-bill" data-testid="network-bill">
        <caption>Bill of quantities, including cable by type</caption>
        <thead><tr><th scope="col">Item</th><th scope="col" className="n">Quantity</th></tr></thead>
        <tbody>
          {Object.entries(cable).map(([k, v]) => <tr key={`cable-${k}`}><th scope="row">LV cable: {cableName(k)}</th><td className="n"><Num v={val(v)} digits={1} /></td></tr>)}
          {Object.entries(mvCable).map(([k, v]) => <tr key={`mv-cable-${k}`}><th scope="row">MV cable: {cableName(k)}</th><td className="n"><Num v={val(v)} digits={1} /></td></tr>)}
          {Object.entries(bill).map(([k, v]) => <tr key={k}><th scope="row">{billName(k)}</th><td className="n"><Num v={val(v)} /></td></tr>)}
        </tbody>
      </table></ScrollBox>
    </>}

    {tab === "lv-or-mv" && <>
      <Headline>{!computed ? "No passing network design was recorded. The available option checks are below." : mvChosen ? "Medium voltage connects the transformer clusters; low voltage reaches their customers." : "Low voltage runs directly from the power house to the customers."}</Headline>
      <p className="note">Low voltage (LV) serves nearby customers. Medium voltage (MV) can carry power farther before a transformer lowers it. When both options are evaluated, capital cost and the value of losses over the project determine the choice.</p>
      <InPlaceOpts study={study} ids={["mv", "cap"]} onAll={() => go("options")} booleanLabels={{ mv: { on: "Compare LV and MV", off: "LV only" }, cap: { on: "Apply cost cap", off: "No cost cap" } }} />
      {Object.keys(cmp).length > 0 ? <table className="t network-bill">
        <caption>Options evaluated at the offer tariff</caption>
        <thead><tr><th>Option</th><th className="n">Capital cost</th><th className="n">Lifetime losses</th></tr></thead>
        <tbody>{[["LV only", "lv_only"], ["MV and LV", "mv_lv"]].map(([name, key]) => <tr key={key}><th scope="row">{name}{computed && (key === "mv_lv") === mvChosen ? " (kept)" : ""}</th><td className="n">{num(cmp, `${key}_usd`) === null ? "No passing design recorded" : usd(num(cmp, `${key}_usd`), 0)}</td><td className="n">{usd(num(cmp, `${key}_losses_pv_usd`), 0)}</td></tr>)}</tbody>
      </table> : <p>The MV alternative was not evaluated in this run.</p>}
      {optionsSaid ? (
        <div data-testid="network-options">
          <p className="note">{optionsSaid}</p>
          {drawable.length > 0 && onOption && (
            <label className="network-option-pick" title="Pick a passing option to draw its route, dashed, over the kept design; it changes only the map.">
              Draw an option&apos;s route
              <select aria-label="Draw an option's route" value={option ?? ""} onChange={(e) => onOption(e.target.value || null)}>
                <option value="">None</option>
                {drawable.map((o) => (
                  <option key={o.id} value={o.id}>
                    {optionName(o)}
                  </option>
                ))}
              </select>
              {routeWords(option, route) && <span className="muted" data-testid="network-option-note">{routeWords(option, route)}</span>}
            </label>
          )}
        </div>
      ) : (
        <p className="note">The map shows the selected design. The alternative's route will appear when its geometry is saved with the comparison.</p>
      )}
      <KV rows={[
        ["Power house", ph.rank === null ? "Saved power-house position" : `Plot ${fmt(ph.rank)}`],
        ["Farthest LV connection", num(b, "power_house", "farthest_m") === null ? "Not recorded" : `${fmt(num(b, "power_house", "farthest_m"))} m`],
        ["LV reach target", num(b, "power_house", "reach_m") === null ? "No target recorded" : `${fmt(num(b, "power_house", "reach_m"))} m${at(b, "power_house", "within_reach") === false ? " (exceeded)" : ""}`],
        ["Other plots checked", plots && Array.isArray(plots.plots) ? `${plots.plots.length}${rec ? `; plot ${fmt(num(rec, "rank"))} saves ${usd(num(rec, "saves_usd"), 0)}` : "; no cheaper passing alternative recorded"}` : "No alternative-plot result recorded"],
        ...(mvChosen ? [
          ["MV line", `${fmt(num(mv, "design", "mv_route_m"))} m`],
          ["Transformers", fmt(num(mv, "design", "transformers"))],
          ["Step-up at the power house", `${fmt(num(mv, "design", "step_up_kva"))} kVA`],
        ] as [string, string][] : []),
      ]} />
      {reachExplanation && <p className="note" data-testid="lv-reach-explanation">{reachExplanation} <button className="link" onClick={() => go("network", "checks")}>See Checks</button>.</p>}
      <p className="note">Losses valued at {usd(num(b, "choice", "loss_value_usd_kwh"), 3)}/kWh over {fmt(num(b, "choice", "project_years"))} years, discounted at {num(b, "choice", "discount_rate") === null ? "an unrecorded rate" : `${fmt(num(b, "choice", "discount_rate")! * 100, 1)}%`}. {str(b, "choice", "capex_only", "kind") ? `Capital cost alone would choose ${str(b, "choice", "capex_only", "kind") === "mv_lv" ? `MV and LV with ${fmt(num(b, "choice", "capex_only", "transformers"))} transformers` : `LV with ${fmt(num(b, "choice", "capex_only", "lv_feeders"))} feeders`}.` : ""}</p>
    </>}

    {tab === "in-full" && <InFull>
      <AllOutputs title="Network output in full" output="block7" data={b} />
      {cap && <AllOutputs title="Connection cost cap in full" output="block7_connect" data={cap} />}
      {plots && <AllOutputs title="Plot search in full" output="block7_plots" data={plots} />}
    </InFull>}
  </div>;
}
