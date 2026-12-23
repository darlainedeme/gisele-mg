// Page 2's tab "Seen and said" (board ContextSeen): what is written, photographed and reported
// about the place, read on request from Wikidata, Wikipedia, Wikimedia Commons, GDELT, ReliefWeb
// and GDACS and kept for the day. Nothing here enters the run. News is a lead, never a fact.
//
// each section says in a line what it is; a source or a read that failed
// reads plainly ("did not answer this time"), with the server's words on hover.

import { useEffect, useMemo, useState } from "react";
import { fmt } from "../components/Num";
import { Block, More, PageHead, ScrollBox } from "../components/ui";
import { PlannedHere } from "../components/Planned";
import { siteLayer } from "../map/MapView";
import { api } from "../api";
import type { PageProps } from "../App";
import { groundPhotos, languageName, plainEmpty, plainHeadline, plainNote, plainReason, readerSource, sourceState, type Seen, type SeenLead } from "../seen";
import { usePageMap } from "./maps";
import { useNarrativeExtra } from "../narrativeExtra";

const SHOWN_LEADS = 6;
const SHOWN_PHOTOS = 6;

function useSeen(runId: string | null): { s: Seen | null; error: string | null } {
  const [got, setGot] = useState<{ runId: string; s: Seen | null; error: string | null } | null>(null);
  useEffect(() => {
    let active = true;
    if (!runId) return;
    void api
      .seen(runId)
      .then((s) => active && setGot({ runId, s, error: null }))
      .catch((e: unknown) => active && setGot({ runId, s: null, error: e instanceof Error ? e.message : String(e) }));
    return () => {
      active = false;
    };
  }, [runId]);
  return got && got.runId === runId ? { s: got.s, error: got.error } : { s: null, error: null };
}

function LeadRows({ items }: { items: SeenLead[] }) {
  return (
    <table className="t" data-testid="seen-leads">
      <tbody>
        {items.map((l, i) => (
          <tr key={`${l.link}-${i}`}>
            <td className="num">{l.date ?? "undated"}</td>
            <td>
              <a href={l.link} target="_blank" rel="noreferrer noopener">
                {l.headline ? plainHeadline(l.headline) : "untitled"}
              </a>
            </td>
            <td>
              {readerSource(l.source)}
              {l.via !== l.source && <span className="note"> via {readerSource(l.via)}</span>}
            </td>
            <td>
              <span className="chip level">unverified</span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A section with nothing to show: why, plainly, with the server's words on hover. */
function Empty({ s, none }: { s: { available: boolean; note: string | null }; none: string }) {
  return (
    <div className="note" title={s.available ? undefined : plainReason(s.note)}>
      {plainEmpty(s, none)}
    </div>
  );
}

export function SeenPage({ study, setMap }: PageProps) {
  const { s, error } = useSeen(study.runId);
  // the finding sentence counts what the tab lists: the news items and reports, and the photos
  // taken within the tab's radius
  useNarrativeExtra("context/seen-and-said", seenFigures(s));
  const layers = useMemo(() => [...siteLayer(study.site?.geometry ?? null)], [study.site]);
  usePageMap(setMap, layers, null);
  return <SeenView s={s} error={error} />;
}

/** The finding sentence's count: the leads and the ground photos the tab lists, or none before the
 * answer has come. */
export function seenFigures(s: Seen | null): { n_items: string } | null {
  if (!s) return null;
  const saved = s.rule.photos_radius_km?.value;
  const n = (s.news.items ?? []).length + groundPhotos(s.photos.items ?? [], typeof saved === "number" ? saved : 10).length;
  return { n_items: fmt(n, 0) };
}

/** The tab as it reads an answer: the text, the photos and the leads, each saying why when
 * it has nothing to show. */
export function SeenView({ s, error }: { s: Seen | null; error: string | null }) {
  const savedRadius = s?.rule.photos_radius_km?.value;
  const radius = typeof savedRadius === "number" ? savedRadius : 10;
  const sources = Object.entries(s?.news.sources ?? {});
  const leads = s?.news.items ?? [];
  const [failed, setFailed] = useState<Set<string>>(() => new Set());
  const ground = groundPhotos(s?.photos.items ?? [], radius);
  const photos = ground.filter((p) => !failed.has(p.title));
  const shownPhotos = photos.slice(0, SHOWN_PHOTOS);

  return (
    <>
      <PageHead n={2} title="Seen and said" question="What is written, photographed and reported about this place?" page="context" />
      <div className="note" data-testid="seen-note">
        Read on request from public sources{s ? ` on ${s.read_on}` : ""} and kept for the day. Nothing here enters the study's numbers.
      </div>
      {!s && !error && <div className="note">Reading the online encyclopaedia, the photos people share and the news sources: the first read of a site takes seconds.</div>}
      {/* the planned line above the scroll box, since nothing follows a box that scrolls */}
      <PlannedHere page="context" tab="seen-and-said" />
      {error && (
        <div className="note" title={plainReason(error)} data-testid="seen-error">
          Seen and said could not be read just now. The rest of the study is unaffected; open the tab again later.
        </div>
      )}
      {s && (
        <ScrollBox label="Seen and said">
          <Block title="What is written" how={`Wikidata through the Overture division's id, Wikipedia Portuguese first. ${s.text.licence}.`}>
            <p className="note seen-why">What an online encyclopaedia says about the district and the province, in the language it says most in.</p>
            {s.text.items.length === 0 && <Empty s={s.text} none="Nothing is written about this district or province yet." />}
            {s.text.items.map((t) => (
              <div key={t.qid} className="seen-text" data-testid="seen-text">
                {/* no item ids and no source names for a reader */}
                <b>{t.label ?? t.division}</b> <span className="note">({t.level}{t.population !== null ? `, population ${fmt(t.population, 0)}${t.population_year ? ` in ${t.population_year}` : ""}` : ""})</span>
                {t.wikipedia?.extract && (
                  <p>
                    {t.wikipedia.extract}{" "}
                    <a href={t.wikipedia.link} target="_blank" rel="noreferrer noopener">
                      The article, in {languageName(t.wikipedia.lang)}
                    </a>
                  </p>
                )}
              </div>
            ))}
            {s.text.items.length > 0 && s.text.note && (
              <div className="note" title={plainReason(s.text.note)}>
                {plainNote(s.text.note)}
              </div>
            )}
          </Block>
          <Block title={`Photos within ${radius} km`} how={`Wikimedia Commons, nearest first. ${s.photos.licence}.`}>
            <p className="note seen-why">Ground-level photos of the land, roads and buildings near the site.</p>
            {ground.length === 0 && <Empty s={s.photos} none="No photos found near this site." />}
            {ground.length > 0 && photos.length === 0 && (
              <div className="note" data-testid="seen-photos-failed">
                The photos could not be shown just now.
              </div>
            )}
            {/* a photo that does not load is left out, never shown as its broken image's words */}
            <div className="seen-photos" data-testid="seen-photos">
              {shownPhotos.map((p) => (
                <a key={p.title} href={p.link ?? undefined} target="_blank" rel="noreferrer noopener" title={`${p.title}${p.author ? `, ${p.author}` : ""}${p.licence ? `, ${p.licence}` : ""}`}>
                  {p.thumb && <img src={p.thumb} alt="" loading="lazy" onError={() => setFailed((f) => new Set(f).add(p.title))} />}
                  <span className="note">{p.km !== null ? `${fmt(p.km, 1)} km` : ""}{p.licence ? ` · ${p.licence}` : ""}</span>
                </a>
              ))}
            </div>
            {photos.length > SHOWN_PHOTOS && <div className="note">{photos.length - SHOWN_PHOTOS} more online.</div>}
          </Block>
          <Block
            title={`News leads${s.news.district ? ` for ${s.news.district}` : ""}, unverified`}
            how={`Headline, source, date and link only, since ${s.news.since ?? "the window's start"}. A lead to follow up, never a fact.`}
          >
            <p className="note seen-why">News and disaster alerts that name the district: leads to follow up on the ground, never facts.</p>
            <div className="note" data-testid="seen-sources">
              {sources.map(([name, src], i) => (
                <span key={name} title={src.available ? undefined : plainReason(src.note)}>
                  {i > 0 && " · "}
                  {readerSource(name)}: {sourceState(src)}
                </span>
              ))}
            </div>
            {leads.length === 0 && <Empty s={s.news} none="No news names the district in the window." />}
            {leads.length > 0 && <LeadRows items={leads.slice(0, SHOWN_LEADS)} />}
            {leads.length > SHOWN_LEADS && (
              <More title="More leads" count={leads.length - SHOWN_LEADS}>
                <LeadRows items={leads.slice(SHOWN_LEADS)} />
              </More>
            )}
          </Block>
        </ScrollBox>
      )}
    </>
  );
}
