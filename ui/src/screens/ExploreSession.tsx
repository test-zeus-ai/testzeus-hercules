import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "wouter";
import { Field } from "../components/Field";
import { Icon } from "../components/Icon";
import { LiveView } from "../components/LiveView";
import { ApiError, api, patch, post } from "../lib/api";
import { FINISHED, LEVERS, formFromSpec, charterCounts, eventLine, findingSummary, isSessionView, leverLabel, missionLabel, sessionCost, sessionTime, stateLabel, timeShare, toReview, type Charter, type ExploreEvent, type SessionView } from "../lib/explore";
import { useI18n, type MessageKey, rich } from "../lib/i18n";
import { formatDuration } from "../lib/format";
import { SessionStatus, SeverityBadge, StartExploreDialog, useFindings } from "./Explore";

const FEED_KEPT = 300;

/** One exploration session, live: its explorers' browsers, charters (steerable), the clue and finding feed, coverage gaps. */
export function ExploreSessionScreen({ sessionId }: { sessionId: string }) {
  const client = useQueryClient();
  const i18n = useI18n();
  const { t, tn } = i18n;
  const since = useRef(0);
  const [feed, setFeed] = useState<ExploreEvent[]>([]);
  const session = useQuery({
    queryKey: ["explore", sessionId],
    queryFn: async ({ signal }) => {
      const view = await api<SessionView>(`/api/explore/${encodeURIComponent(sessionId)}?wait_s=10&since=${since.current}`, { guard: isSessionView, signal });
      const events = view.events ?? [];
      if (events.length) {
        since.current = view.last_seq ?? since.current;
        setFeed((previous) => [...previous, ...events].slice(-FEED_KEPT));
      }
      return view;
    },
    refetchInterval: (query) => (query.state.data && FINISHED.has(query.state.data.status) ? false : 300),
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
  });
  const view = session.data;
  const ledger = useFindings();
  const [, navigate] = useLocation();
  const [again, setAgain] = useState(false);
  useEffect(() => {
    if (view && FINISHED.has(view.status)) void client.invalidateQueries({ queryKey: ["explore"], exact: true });
  }, [view?.status, client, view]);

  if (session.isError && !view) {
    const message = (session.error as Error).message;
    return (
      <section className="page">
        <h1>{t("explore.sessionTitle", { id: sessionId })}</h1>
        <p className="callout callout-fail">{message}</p>
        <p>
          {rich(t("explore.readOnlyNote"), {
            report: <a href={`/api/explore/${encodeURIComponent(sessionId)}/report`}>{t("explore.openReport")}</a>,
            back: <Link href="/explore">{t("explore.backToExplore")}</Link>,
          })}
        </p>
      </section>
    );
  }
  if (!view) return <p className="muted page">{t("explore.loadingSession")}</p>;
  const live = !FINISHED.has(view.status);
  const counts = charterCounts(view.charters);
  const running = view.charters.filter((charter) => charter.status === "running" && charter.run_id);
  const stateOf = new Map((ledger.data?.findings ?? []).map((finding) => [finding.id, finding.state]));
  const current = view.findings.map((finding) => ({ ...finding, state: stateOf.get(finding.id) ?? finding.state }));
  const waiting = toReview(current);
  const time = sessionTime(view, formatDuration, i18n);
  const mission = missionLabel(view.spec.mission, i18n);

  return (
    <section className="page explore-session" aria-labelledby="session-title">
      <header className="page-head">
        <div>
          <p className="crumbs">
            <Link href="/explore">{t("nav.explore")}</Link> / <span className="mono">{view.id}</span>
          </p>
          <h1 id="session-title">{view.spec.prompt || mission}</h1>
          <p className="page-sub">
            <SessionStatus status={view.status} /> {view.phase_detail || view.message} · {view.spec.base_url || view.spec.environment || view.spec.start_case}
          </p>
        </div>
        <div className="head-actions">
          <a className="button" href={`/api/explore/${encodeURIComponent(view.id)}/report`} target="_blank" rel="noopener noreferrer" aria-disabled={live}>
            <Icon name="link" size={14} /> {t("explore.report")}
          </a>
          {live ? (
            <StopButton sessionId={view.id} />
          ) : (
            <button type="button" className="button button-primary" onClick={() => setAgain(true)}>
              <Icon name="compass" size={14} /> {t("explore.runAgain")}
            </button>
          )}
        </div>
      </header>
      {again ? (
        <StartExploreDialog
          initial={formFromSpec(view.spec as SessionView["spec"] & Record<string, unknown>)}
          onClose={() => setAgain(false)}
          onStarted={(id) => {
            setAgain(false);
            navigate(`/explore/${id}`);
          }}
        />
      ) : null}

      <div className="explore-stats" role="group" aria-label={t("explore.glance")}>
        <div className="stat">
          <span className="stat-label">{t("explore.col.time")}</span>
          <span className="stat-value" title={time.title}>
            {time.text}
          </span>
          {live ? (
            <span className="time-bar" aria-hidden="true">
              <span className="time-bar-fill" style={{ transform: `scaleX(${timeShare(view)})` }} />
            </span>
          ) : null}
        </div>
        <div className="stat">
          <span className="stat-label">{t("explore.stat.charters")}</span>
          <span className="stat-value">
            {t("explore.chartersCounts", { running: counts.running, queued: counts.queued, done: counts.done })}
          </span>
        </div>
        <div className="stat">
          <span className="stat-label">{t("explore.stat.clues")}</span>
          <span className="stat-value">
            {view.clues} → {view.findings.length}
          </span>
        </div>
        <div className="stat">
          <span className="stat-label">{t("explore.stat.cost")}</span>
          <span className="stat-value" title={view.cost_estimated ? t("explore.costNote") : undefined}>
            {sessionCost(view)}
          </span>
        </div>
      </div>

      {!live ? (
        <div className={`callout ${waiting ? "callout-warn" : "callout-note"} next-step`} role="status">
          {waiting ? (
            <>
              <span>
                {tn("explore.waitDecision", waiting)}
              </span>
              <Link href="/explore?tab=findings" className="button button-primary button-small">
                {t("explore.reviewFindings")}
              </Link>
            </>
          ) : view.findings.length ? (
            <span>{t("explore.allDecided")}</span>
          ) : (
            <span>{t("explore.noFindings")}</span>
          )}
        </div>
      ) : (
        <SwarmSize view={view} />
      )}

      {live && running.length ? (
        <section className="panel" aria-labelledby="explorers-title">
          <div className="panel-head">
            <h2 id="explorers-title">{t("explore.explorersLive")}</h2>
          </div>
          <div className="explorer-grid">
            {running.map((charter) => (
              <figure key={charter.id} className="explorer-tile">
                <LiveView runId={charter.run_id as string} active paused={false} fallbackRef={null} />
                <figcaption>
                  <Link href={`/runs/${charter.run_id}`}>{charter.title}</Link>
                </figcaption>
              </figure>
            ))}
          </div>
        </section>
      ) : null}

      <div className="explore-columns">
        <section className="panel" aria-labelledby="findings-title">
          <div className="panel-head">
            <h2 id="findings-title">{t("explore.tab.findings")}</h2>
          </div>
          {view.findings.length === 0 ? (
            <p className="empty-note">{live ? t("explore.noneYet") : t("explore.noneDone")}</p>
          ) : (
            <ul className="finding-list">
              {current.map((finding) => (
                <SessionFinding key={finding.id} finding={finding} />
              ))}
            </ul>
          )}
          {view.ux_notes.length ? (
            <>
              <h3>{t("explore.uxNotes")}</h3>
              <ul>
                {view.ux_notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            </>
          ) : null}
        </section>
        <section className="panel" aria-labelledby="feed-title">
          <div className="panel-head">
            <h2 id="feed-title">{t("explore.feed")}</h2>
          </div>
          {!live && feed.length === 0 ? <p className="empty-note">{t("explore.feedGone")}</p> : null}
          <ol className="explore-feed" aria-live="polite">
            {feed
              .map((event) => ({ event, line: eventLine(event, i18n) }))
              .filter((item) => item.line !== null)
              .slice(-80)
              .reverse()
              .map(({ event, line }) => (
                <li key={event.seq} className={`feed-${line?.tone}`}>
                  {line?.text}
                </li>
              ))}
          </ol>
        </section>
      </div>

      <Charters view={view} />
      <Coverage view={view} />
    </section>
  );
}

function StopButton({ sessionId }: { sessionId: string }) {
  const client = useQueryClient();
  const { t } = useI18n();
  const stop = useMutation({ mutationFn: () => post(`/api/explore/${encodeURIComponent(sessionId)}/stop`), onSuccess: () => void client.invalidateQueries({ queryKey: ["explore", sessionId] }) });
  return (
    <button type="button" className="button button-danger" onClick={() => stop.mutate()} disabled={stop.isPending}>
      <Icon name="stop" size={14} /> {stop.isPending || stop.isSuccess ? t("explore.stopping") : t("explore.stop")}
    </button>
  );
}

function SwarmSize({ view }: { view: SessionView }) {
  const client = useQueryClient();
  const { t } = useI18n();
  const [workers, setWorkers] = useState(String(view.workers));
  const [reproducers, setReproducers] = useState(String(view.reproducers));
  const change = useMutation({
    mutationFn: () => patch<SessionView>(`/api/explore/${encodeURIComponent(view.id)}`, { workers: Number(workers), reproducers: Number(reproducers), by: "the tester UI" }, isSessionView),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["explore", view.id] }),
  });
  const live = !FINISHED.has(view.status);
  const dirty = Number(workers) !== view.workers || Number(reproducers) !== view.reproducers;
  return (
    <section className="panel swarm" aria-labelledby="swarm-title">
      <div className="panel-head">
        <h2 id="swarm-title">{t("explore.swarm")}</h2>
        <span className="muted">{t("explore.swarmNote")}</span>
      </div>
      <form
        className="field-row swarm-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (dirty) change.mutate();
        }}
      >
        <Field id="swarm-workers" label={t("explore.explorersLabel")}>
          <input type="number" min={1} max={64} value={workers} disabled={!live} onChange={(event) => setWorkers(event.target.value)} />
        </Field>
        <Field id="swarm-reproducers" label={t("explore.reproducersLabel")}>
          <input type="number" min={1} max={16} value={reproducers} disabled={!live} onChange={(event) => setReproducers(event.target.value)} />
        </Field>
        <div className="form-actions">
          <button type="submit" className="button" disabled={!live || !dirty || change.isPending}>
            {t("explore.apply")}
          </button>
        </div>
      </form>
      {change.isError ? <p className="callout callout-fail">{(change.error as Error).message}</p> : null}
      {view.size_changes.length ? (
        <ul className="audit">
          {view.size_changes.map((item, index) => (
            <li key={index}>
              {item.by}: {item.workers ? t("explore.sizeExplorers", { change: item.workers.join(" → ") }) : ""}
              {item.workers && item.reproducers ? ", " : ""}
              {item.reproducers ? t("explore.sizeReproducers", { change: item.reproducers.join(" → ") }) : ""}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function SessionFinding({ finding }: { finding: SessionView["findings"][number] }) {
  const i18n = useI18n();
  return (
    <li>
      <Link href={`/explore?tab=findings&finding=${encodeURIComponent(finding.id)}`} className="finding-row">
        <SeverityBadge finding={finding} />
        <span className="finding-title">{finding.title}</span>
        {findingSummary(finding) ? <span className="finding-summary">{findingSummary(finding)}</span> : null}
        <span className="finding-meta">
          <span className={`state-tag state-${finding.state}`}>{stateLabel(finding.state, i18n)}</span>
          {i18n.t("explore.reproducedMeta", { oracle: finding.oracle.replace(/_/g, " "), count: finding.reproduced_recorded })}
        </span>
      </Link>
    </li>
  );
}

const CHARTER_KINDS = new Set<string>(["setup", "recon", "explore", "dig"]);
const CHARTER_ORDER: Record<Charter["status"], number> = { running: 0, queued: 1, done: 2, failed: 3, stopped: 4, vetoed: 5 };

function Charters({ view }: { view: SessionView }) {
  const client = useQueryClient();
  const i18n = useI18n();
  const { t } = i18n;
  const live = !FINISHED.has(view.status);
  const [title, setTitle] = useState("");
  const [area, setArea] = useState("/");
  const [lever, setLever] = useState("inputs");
  const refresh = () => void client.invalidateQueries({ queryKey: ["explore", view.id] });
  const steer = useMutation({ mutationFn: ({ id, action }: { id: string; action: "pin" | "veto" }) => post(`/api/explore/${encodeURIComponent(view.id)}/charters/${encodeURIComponent(id)}`, { action, by: "the tester UI" }), onSuccess: refresh });
  const add = useMutation({
    mutationFn: () => post(`/api/explore/${encodeURIComponent(view.id)}/charters`, { title: title.trim(), area: area.trim() || "/", levers: [lever], pinned: true, by: "the tester UI" }),
    onSuccess: () => {
      setTitle("");
      refresh();
    },
  });
  const sorted = [...view.charters].sort((left, right) => CHARTER_ORDER[left.status] - CHARTER_ORDER[right.status] || right.priority - left.priority);
  return (
    <section className="panel" aria-labelledby="charters-title">
      <div className="panel-head">
        <h2 id="charters-title">{t("explore.charters")}</h2>
      </div>
      {live ? (
        <form
          className="field-row charter-add"
          onSubmit={(event) => {
            event.preventDefault();
            if (title.trim()) add.mutate();
          }}
        >
          <Field id="charter-title" label={t("explore.addCharter")} help={t("explore.addCharterHelp")}>
            <input type="text" value={title} placeholder={t("explore.charterPlaceholder")} onChange={(event) => setTitle(event.target.value)} />
          </Field>
          <Field id="charter-area" label={t("explore.area")}>
            <input type="text" value={area} onChange={(event) => setArea(event.target.value)} />
          </Field>
          <Field id="charter-lever" label={t("explore.lever")}>
            <select value={lever} onChange={(event) => setLever(event.target.value)}>
              {LEVERS.map((item) => (
                <option key={item} value={item}>
                  {leverLabel(item, i18n)}
                </option>
              ))}
            </select>
          </Field>
          <div className="form-actions">
            <button type="submit" className="button" disabled={!title.trim() || add.isPending}>
              <Icon name="plus" size={13} /> {t("explore.add")}
            </button>
          </div>
        </form>
      ) : null}
      {add.isError || steer.isError ? <p className="callout callout-fail">{((add.error ?? steer.error) as Error).message}</p> : null}
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">{t("dash.col.status")}</th>
              <th scope="col">{t("explore.col.charter")}</th>
              <th scope="col">{t("explore.col.area")}</th>
              <th scope="col" className="num">
                {t("explore.col.priority")}
              </th>
              <th scope="col">
                <span className="visually-hidden">{t("explore.col.steer")}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((charter) => (
              <tr key={charter.id}>
                <td>
                  <span className={`tag tag-charter-${charter.status}`}>{t(`explore.charterStatus.${charter.status}` as MessageKey)}</span>
                </td>
                <td>
                  {charter.run_id ? <Link href={`/runs/${charter.run_id}`}>{charter.title}</Link> : charter.title}
                  <span className="run-meta">
                    {CHARTER_KINDS.has(charter.kind) ? t(`explore.kind.${charter.kind}` as MessageKey) : charter.kind}
                    {charter.levers.length ? ` · ${charter.levers.map((lever) => leverLabel(lever, i18n)).join(", ")}` : ""}
                    {charter.origin === "person" ? t("explore.addedByPerson") : ""}
                    {charter.pinned ? t("explore.pinned") : ""}
                  </span>
                </td>
                <td className="mono">{charter.area}</td>
                <td className="num">{charter.priority.toFixed(2)}</td>
                <td className="cell-actions">
                  {live && charter.status === "queued" ? (
                    <>
                      <button type="button" className="button button-small" disabled={charter.pinned} onClick={() => steer.mutate({ id: charter.id, action: "pin" })}>
                        {t("explore.runNext")}
                      </button>
                      <button type="button" className="button button-small button-ghost" onClick={() => steer.mutate({ id: charter.id, action: "veto" })}>
                        {t("explore.neverRun")}
                      </button>
                    </>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Coverage({ view }: { view: SessionView }) {
  const i18n = useI18n();
  const { t } = i18n;
  const coverage = view.coverage ?? {};
  return (
    <section className="panel" aria-labelledby="coverage-title">
      <div className="panel-head">
        <h2 id="coverage-title">{t("explore.coverage")}</h2>
        <span className="muted">{t("explore.coverageNote")}</span>
      </div>
      <p>
        {t("explore.coverageLine", { routes: (coverage.routes_seen ?? []).join(", ") || t("explore.noneYetShort"), states: coverage.states_seen ?? 0, moves: coverage.moves_tried ?? 0 })}
      </p>
      {coverage.gaps?.length ? (
        <ul>
          {coverage.gaps.map((gap) => (
            <li key={gap.route}>
              <span className="mono">{gap.route}</span>
              {t("explore.leversNotUsed", { levers: gap.levers_not_used.map((lever) => leverLabel(lever, i18n)).join(", ") })}
            </li>
          ))}
        </ul>
      ) : null}
      {coverage.charters_not_run?.length ? (
        <>
          <h3>{t("explore.nextCharters")}</h3>
          <ul>
            {coverage.charters_not_run.slice(0, 15).map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}
