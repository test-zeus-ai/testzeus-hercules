import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useSearch } from "wouter";
import { Field } from "../components/Field";
import { Icon } from "../components/Icon";
import { Modal } from "../components/Modal";
import { OptionGroup } from "../components/RunOptionsFields";
import { api, post } from "../lib/api";
import {
  CASE_DECISIONS,
  EMPTY_START,
  FINISHED,
  formFromSpec,
  isUnfilled,
  LEVERS,
  MISSIONS,
  NEEDS_REASON,
  STATE_LABELS,
  TRANSITIONS,
  caseHelp,
  caseLabel,
  leverLabel,
  missionHelp,
  missionLabel,
  stateLabel,
  findingSummary,
  isFindingList,
  isSessionList,
  isSessionView,
  quickDecisions,
  sessionCost,
  sessionTime,
  severityText,
  specFromForm,
  toReview,
  type CaseDecision,
  type Finding,
  type Precision,
  type Preflight,
  type QuickDecision,
  type SessionView,
  type StartForm,
} from "../lib/explore";
import { formatCost, formatDuration, formatTime } from "../lib/format";
import type { CaseEntry, Environment } from "../lib/types";
import { useDebounced } from "../lib/useDebounced";
import { useI18n, type MessageKey } from "../lib/i18n";

export const SESSIONS_POLL_MS = 3000;

export interface FindingsData {
  findings: Finding[];
  precision: Precision;
  /** Who is triaging when nobody says: the project's git user.name. */
  you?: string;
}

/** The project's findings ledger, shared by the tab badge, the ledger and the triage form. */
export function useFindings() {
  return useQuery({ queryKey: ["explore-findings"], queryFn: () => api<FindingsData>("/api/explore/findings", { guard: isFindingList }) });
}

/** The Explore page: sessions (live and past) and the project's findings ledger. */
export function ExploreScreen() {
  const search = useSearch();
  const [location, navigate] = useLocation();
  const tab = new URLSearchParams(search).get("tab") === "findings" ? "findings" : "sessions";
  const { t } = useI18n();
  const [starting, setStarting] = useState(false);
  // Bumped by each tab switch: the tab's list remounts and its items fade in one after another (not on first load).
  const [switches, setSwitches] = useState(0);
  const findings = useFindings();
  const waiting = findings.data ? toReview(findings.data.findings) : 0;
  return (
    <section className="page" aria-labelledby="explore-title">
      <header className="page-head">
        <div>
          <h1 id="explore-title">
            {t("nav.explore")} <span className="tag tag-beta">{t("app.beta")}</span>
          </h1>
          <p className="page-sub">{t("explore.sub")}</p>
        </div>
        <button type="button" className="button button-primary" onClick={() => setStarting(true)}>
          <Icon name="compass" size={14} /> {t("explore.startExploring")}
        </button>
      </header>
      <div className="toolbar">
        <div className="segmented" role="group" aria-label={t("explore.show")}>
          {(["sessions", "findings"] as const).map((item) => (
            <button key={item} type="button" className={`segment${tab === item ? " segment-on" : ""}`} aria-pressed={tab === item} onClick={() => {
                if (item === tab) return;
                navigate(`${location}${item === "findings" ? "?tab=findings" : ""}`, { replace: true });
                setSwitches((count) => count + 1);
              }}>
              {item === "sessions" ? t("explore.tab.sessions") : t("explore.tab.findings")}
              {item === "findings" && waiting ? (
                <span className="count-badge" title={t("explore.waitingTitle", { count: waiting })}>
                  {t("explore.toReview", { count: waiting })}
                </span>
              ) : null}
            </button>
          ))}
        </div>
      </div>
      <div key={switches} className={switches ? "stagger-in" : undefined}>
        {tab === "sessions" ? <SessionList onStart={() => setStarting(true)} /> : <FindingsLedger />}
      </div>
      {starting ? <StartExploreDialog onClose={() => setStarting(false)} onStarted={(id) => navigate(`/explore/${id}`)} /> : null}
    </section>
  );
}

function SessionList({ onStart }: { onStart: () => void }) {
  const [, navigate] = useLocation();
  const i18n = useI18n();
  const { t, tn, locale } = i18n;
  const sessions = useQuery({
    queryKey: ["explore"],
    queryFn: () => api<{ sessions: SessionView[] }>("/api/explore", { guard: isSessionList }),
    refetchInterval: (query) => (query.state.data?.sessions.some((item) => !FINISHED.has(item.status)) ? SESSIONS_POLL_MS : 15_000),
  });
  const ledger = useFindings();
  const stateOf = new Map((ledger.data?.findings ?? []).map((finding) => [finding.id, finding.state]));
  const waitingIn = (item: SessionView) => toReview((item.findings ?? []).map((finding) => ({ state: stateOf.get(finding.id) ?? finding.state })));
  if (sessions.isError) return <p className="callout callout-fail">{t("explore.sessionsError", { message: (sessions.error as Error).message })}</p>;
  if (sessions.isPending) return <p className="muted">{t("explore.sessionsLoading")}</p>;
  const list = sessions.data.sessions;
  if (!list.length) {
    return (
      <div className="empty">
        <div className="empty-hero">
          <p className="empty-title">{t("explore.emptyTitle")}</p>
          <p>{t("explore.emptyBody")}</p>
          <button type="button" className="button" onClick={onStart}>
            {t("explore.startFirst")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <div className="table-wrap">
      <table className="table runs-table">
        <thead>
          <tr>
            <th scope="col">{t("dash.col.status")}</th>
            <th scope="col">{t("explore.col.session")}</th>
            <th scope="col">{t("explore.col.swarm")}</th>
            <th scope="col">{t("dash.col.started")}</th>
            <th scope="col" className="num">
              {t("explore.col.time")}
            </th>
            <th scope="col" className="num">
              {t("explore.col.findings")}
            </th>
            <th scope="col" className="num">
              {t("explore.col.cost")}
            </th>
          </tr>
        </thead>
        <tbody>
          {list.map((item) => (
            <tr
              key={item.id}
              onClick={(event) => {
                if ((event.target as HTMLElement).closest("a,button")) return;
                navigate(`/explore/${item.id}`);
              }}
            >
              <td>
                <SessionStatus status={item.status} />
              </td>
              <td className="cell-case">
                <Link href={`/explore/${item.id}`} className="run-title">
                  {item.spec?.prompt || missionLabel(item.spec?.mission, i18n)}
                </Link>
                <span className="run-meta mono">
                  {item.id} · {item.spec?.base_url || item.spec?.environment || item.spec?.start_case}
                </span>
              </td>
              <td className="nowrap">
                {t("explore.swarmPair", { explorers: tn("explore.explorers", item.workers), reproducers: tn("explore.reproducers", item.reproducers) })}
              </td>
              <td className="nowrap">{formatTime(item.started_at, locale)}</td>
              <td className="num" title={sessionTime(item, formatDuration, i18n).title}>
                {sessionTime(item, formatDuration, i18n).text}
              </td>
              <td className="num">
                {item.findings?.length ?? 0}
                {waitingIn(item) ? <span className="muted"> · {t("explore.toReview", { count: waitingIn(item) })}</span> : null}
              </td>
              <td className="num" title={item.cost_estimated ? t("explore.costNote") : undefined}>
                {sessionCost(item)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const SESSION_STATUSES = new Set(["starting", "recon", "exploring", "reproducing", "stopping", "finished", "failed", "stopped"]);
const SESSION_CHIP: Record<string, string> = { starting: "queued", recon: "running", exploring: "running", reproducing: "running", stopping: "paused", finished: "passed", failed: "error", stopped: "cancelled" };

export function SessionStatus({ status }: { status: string }) {
  const { t } = useI18n();
  return (
    <span className={`chip chip-${SESSION_CHIP[status] ?? status}`}>
      <span className="chip-dot" aria-hidden="true" />
      {SESSION_STATUSES.has(status) ? t(`explore.status.${status}` as MessageKey) : status}
    </span>
  );
}

// --------------------------------------------------------------------------- starting a session

export function StartExploreDialog({ onClose, onStarted, initial }: { onClose: () => void; onStarted: (id: string) => void; initial?: StartForm }) {
  const client = useQueryClient();
  const i18n = useI18n();
  const { t, tn } = i18n;
  const recent = useQuery({ queryKey: ["explore"], queryFn: () => api<{ sessions: SessionView[] }>("/api/explore", { guard: isSessionList }), enabled: !initial });
  const [form, setForm] = useState<StartForm>(initial ?? EMPTY_START);
  const [prefilled, setPrefilled] = useState(Boolean(initial));
  const [filledFrom, setFilledFrom] = useState<string | null>(null);
  useEffect(() => {
    const last = recent.data?.sessions[0];
    if (prefilled || !last?.spec) return;
    setPrefilled(true);
    setFilledFrom(last.id);
    setForm(formFromSpec(last.spec as SessionView["spec"] & Record<string, unknown>));
  }, [recent.data, prefilled]);
  const set = <K extends keyof StartForm>(key: K, value: StartForm[K]) => setForm((previous) => ({ ...previous, [key]: value }));
  const envs = useQuery({ queryKey: ["environments"], queryFn: () => api<{ environments: Environment[] }>("/api/environments") });
  const cases = useQuery({ queryKey: ["cases"], queryFn: () => api<{ cases: CaseEntry[] }>("/api/cases") });
  const built = specFromForm(form, i18n);
  const spec = "spec" in built ? built.spec : null;
  const debounced = useDebounced(spec ? JSON.stringify(spec) : "", 400);
  const preflight = useQuery({
    queryKey: ["explore-preflight", debounced],
    queryFn: () => post<Preflight>("/api/explore/preflight", JSON.parse(debounced)),
    enabled: Boolean(debounced),
    retry: false,
  });
  const start = useMutation({
    mutationFn: () => post<SessionView>("/api/explore", { ...spec, by: "the tester UI" }, isSessionView),
    onSuccess: (view) => {
      void client.invalidateQueries({ queryKey: ["explore"] });
      onStarted(view.id);
    },
  });
  const problems = preflight.data?.problems ?? [];
  const hostProblem = preflight.data?.host_problem ?? null;
  const blocked = !spec || (problems.length > 0 && !form.allow_more_workers) || Boolean(hostProblem && !form.production_ok);
  const estimate = preflight.data?.estimate;

  return (
    <Modal title={t("explore.startExploring")} onClose={onClose} wide>
      <form
        className="form"
        onSubmit={(event) => {
          event.preventDefault();
          if (!blocked) start.mutate();
        }}
      >
        {filledFrom ? (
          <p className="muted prefill-note">
            {t("explore.prefilled")} (<span className="mono">{filledFrom}</span>){t("start.period")}{" "}
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setFilledFrom(null);
                setForm(EMPTY_START);
              }}
            >
              {t("explore.startBlank")}
            </button>
          </p>
        ) : null}
        <fieldset className="field">
          <legend>{t("explore.where")}</legend>
          <div className="segmented" role="group" aria-label={t("explore.whereLabel")}>
            {(
              [
                ["base_url", t("explore.where.baseUrl")],
                ["environment", t("explore.where.environment")],
                ["start_case", t("explore.where.startCase")],
              ] as const
            ).map(([id, label]) => (
              <button key={id} type="button" className={`segment${form.where === id ? " segment-on" : ""}`} aria-pressed={form.where === id} onClick={() => set("where", id)}>
                {label}
              </button>
            ))}
          </div>
        </fieldset>
        {form.where === "base_url" ? (
          <Field id="explore-base-url" label={t("explore.where.baseUrl")} help={t("explore.baseUrlHelp")}>
            <input type="url" value={form.base_url} placeholder="http://localhost:3000" onChange={(event) => set("base_url", event.target.value)} />
          </Field>
        ) : form.where === "environment" ? (
          <Field id="explore-env" label={t("explore.where.environment")}>
            <select value={form.environment} onChange={(event) => set("environment", event.target.value)}>
              <option value="">{t("explore.choose")}</option>
              {(envs.data?.environments ?? []).map((env) => (
                <option key={env.name} value={env.name}>
                  {env.name}
                  {env.base_url ? ` (${env.base_url})` : ""}
                </option>
              ))}
            </select>
          </Field>
        ) : (
          <Field id="explore-case" label={t("explore.where.startCase")} help={t("explore.startCaseHelp")}>
            <select value={form.start_case} onChange={(event) => set("start_case", event.target.value)}>
              <option value="">{t("explore.choose")}</option>
              {(cases.data?.cases ?? [])
                .filter((item) => item.valid)
                .map((item) => (
                  <option key={item.path} value={item.path}>
                    {item.name}
                  </option>
                ))}
            </select>
          </Field>
        )}
        <div className="field-row">
          <Field id="explore-mission" label={t("explore.missionLabel")} help={missionHelp(form.mission, i18n)}>
            <select value={form.mission} onChange={(event) => set("mission", event.target.value)}>
              {MISSIONS.map((item) => (
                <option key={item.id} value={item.id}>
                  {missionLabel(item.id, i18n)}
                </option>
              ))}
            </select>
          </Field>
          <Field id="explore-minutes" label={t("explore.minutes")}>
            <input type="number" min={1} max={1440} value={form.minutes} onChange={(event) => set("minutes", event.target.value)} />
          </Field>
          <Field id="explore-workers" label={t("explore.explorersLabel")} help={t("explore.explorersHelp")}>
            <input type="number" min={1} max={64} value={form.workers} onChange={(event) => set("workers", event.target.value)} />
          </Field>
          <Field id="explore-reproducers" label={t("explore.reproducersLabel")} help={t("explore.reproducersHelp")}>
            <input type="number" min={1} max={16} value={form.reproducers} onChange={(event) => set("reproducers", event.target.value)} />
          </Field>
        </div>
        <Field id="explore-prompt" label={t("explore.prompt")} help={t("explore.promptHelp")}>
          <textarea rows={2} value={form.prompt} onChange={(event) => set("prompt", event.target.value)} />
        </Field>
        {form.mission === "changed" ? (
          <Field id="explore-changed" label={t("explore.changed")} help={t("explore.changedHelp")}>
            <textarea rows={2} value={form.changed} onChange={(event) => set("changed", event.target.value)} />
          </Field>
        ) : null}
        <OptionGroup title={t("explore.levers")} summary={null}>
          <fieldset className="field">
            <legend>{t("explore.leversLegend")}</legend>
            <div className="field-row">
              {LEVERS.map((lever) => (
                <label key={lever} className="field-check">
                  <input
                    type="checkbox"
                    checked={form.levers.includes(lever)}
                    onChange={(event) => set("levers", event.target.checked ? [...form.levers, lever] : form.levers.filter((item) => item !== lever))}
                  />
                  {leverLabel(lever, i18n)}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="field-row">
            <Field id="explore-cost" label={t("explore.maxCost")}>
              <input type="number" min={0} step="0.5" value={form.max_cost} onChange={(event) => set("max_cost", event.target.value)} />
            </Field>
            <Field id="explore-deny" label={t("explore.deny")} help={t("explore.denyHelp")}>
              <input type="text" value={form.deny_paths} onChange={(event) => set("deny_paths", event.target.value)} />
            </Field>
          </div>
          <label className="field-check">
            <input type="checkbox" checked={form.production_ok} onChange={(event) => set("production_ok", event.target.checked)} />
            {t("explore.ownEnv")}
          </label>
        </OptionGroup>

        <div className="explore-estimate" role="status" aria-live="polite">
          {"error" in built ? (
            <span className={isUnfilled(form) ? "muted" : "field-error"}>{t("explore.toSeeEstimate", { error: built.error })}</span>
          ) : estimate ? (
            <span>
              {t("explore.estimate", { explorers: tn("explore.explorers", estimate.workers), reproducers: tn("explore.reproducers", estimate.reproducers), time: formatDuration(estimate.time_s), decisions: estimate.decisions })}
              {estimate.cost_usd ? t("explore.estimateCost", { cost: formatCost(estimate.cost_usd) }) : ""}
              {t("start.period")}
              {estimate.note ? ` ${estimate.note}.` : ""}
            </span>
          ) : preflight.isError ? (
            <span className="field-error">{(preflight.error as Error).message}</span>
          ) : (
            <span className="muted">{t("explore.estimating")}</span>
          )}
        </div>
        {problems.length ? (
          <div className="callout callout-warn">
            <p>{t("explore.guardRail")}</p>
            <ul>
              {problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
            <label className="field-check">
              <input type="checkbox" checked={form.allow_more_workers} onChange={(event) => set("allow_more_workers", event.target.checked)} />
              {t("explore.startAnyway")}
            </label>
          </div>
        ) : null}
        {hostProblem ? (
          <div className="callout callout-warn">
            <p>{hostProblem}</p>
            <label className="field-check">
              <input type="checkbox" checked={form.production_ok} onChange={(event) => set("production_ok", event.target.checked)} />
              {t("explore.hostMine")}
            </label>
          </div>
        ) : null}
        {start.isError ? <p className="callout callout-fail">{(start.error as Error).message}</p> : null}
        <div className="form-actions">
          <button type="button" className="button button-ghost" onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="submit" className="button button-primary" disabled={blocked || start.isPending}>
            <Icon name="play" size={14} /> {start.isPending ? t("explore.starting") : t("explore.start")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// --------------------------------------------------------------------------- the findings ledger

const OPEN_STATES = new Set(["new", "confirmed", "in_tracker", "verify_fixed"]);
const SEVERITY_RANK: Record<string, number> = { P0: 0, P1: 1, P2: 2, P3: 3 };

/** Findings waiting for a decision first, then the other open ones, then the decided; worst severity first within each. */
function reviewOrder(finding: Finding): number {
  const group = finding.state === "new" ? 0 : OPEN_STATES.has(finding.state) ? 1 : 2;
  return group * 10 + (SEVERITY_RANK[finding.severity ?? finding.proposed_severity] ?? 4);
}

export function FindingsLedger() {
  const search = useSearch();
  const [location, navigate] = useLocation();
  const params = new URLSearchParams(search);
  const selected = params.get("finding");
  const [state, setState] = useState(selected ? "all" : "open");
  const [caseFilter, setCaseFilter] = useState("");
  const i18n = useI18n();
  const { t, tn } = i18n;
  const select = (id: string | null) => {
    const next = new URLSearchParams(search);
    if (id) next.set("finding", id);
    else next.delete("finding");
    navigate(`${location}?${next.toString()}`, { replace: true });
  };
  const findings = useFindings();
  const scrolled = useRef<string | null>(null);
  const scrollTo = (node: HTMLElement | null) => {
    if (node && selected && scrolled.current !== selected) {
      scrolled.current = selected;
      node.scrollIntoView?.({ block: "nearest" });
    }
  };
  if (findings.isError) return <p className="callout callout-fail">{t("explore.findingsError", { message: (findings.error as Error).message })}</p>;
  if (findings.isPending) return <p className="muted">{t("explore.findingsLoading")}</p>;
  const all = findings.data.findings;
  const open = OPEN_STATES;
  const visible = all
    .filter((item) => (state === "open" ? open.has(item.state) : state === "review" ? item.state === "new" : state === "all" ? true : item.state === state))
    .filter((item) => !caseFilter || (item.case ?? "proposed") === caseFilter)
    .sort((a, b) => reviewOrder(a) - reviewOrder(b));
  const precision = findings.data.precision;
  const chosen = all.find((item) => item.id === selected) ?? null;
  const decided = precision.confirmed + precision.dismissed;
  return (
    <div className="explore-findings">
      <div className="toolbar">
        <div className="field-inline">
          <select aria-label={t("explore.filterState")} value={state} onChange={(event) => setState(event.target.value)}>
            <option value="open">{t("explore.filter.open")}</option>
            <option value="review">{t("explore.filter.review")}</option>
            <option value="all">{t("explore.filter.all")}</option>
            {Object.keys(STATE_LABELS).map((id) => (
              <option key={id} value={id}>
                {stateLabel(id, i18n)}
              </option>
            ))}
          </select>
          <select aria-label={t("explore.filterCase")} value={caseFilter} onChange={(event) => setCaseFilter(event.target.value)}>
            <option value="">{t("explore.filter.anyCase")}</option>
            {CASE_DECISIONS.map((decision) => (
              <option key={decision} value={decision}>
                {t("explore.filter.cases", { label: caseLabel(decision, i18n) })}
              </option>
            ))}
          </select>
        </div>
        <p className="muted" title={t("explore.precisionTitle")}>
          {decided ? t("explore.precision", { percent: Math.round((precision.precision ?? 0) * 100), confirmed: precision.confirmed, decided }) : t("explore.nothingDecided")} · {t("explore.toReview", { count: precision.untriaged })}
        </p>
      </div>
      {visible.length === 0 ? (
        <p className="empty-note">
          {state === "review" ? t("explore.nothingToReview") : state === "open" ? t("explore.noneOpen") : t("explore.noneHere")} {t("explore.notAPass")}
        </p>
      ) : (
        <ul className="finding-list">
          {visible.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                id={`finding-${item.id}`}
                ref={selected === item.id ? scrollTo : undefined}
                className={`finding-row${selected === item.id ? " finding-row-on" : ""}${OPEN_STATES.has(item.state) ? "" : " finding-row-closed"}`} onClick={() => select(item.id === selected ? null : item.id)} aria-expanded={selected === item.id}>
                <SeverityBadge finding={item} />
                <span className="finding-title">{item.title}</span>
                {findingSummary(item) ? <span className="finding-summary">{findingSummary(item)}</span> : null}
                <span className="finding-meta">
                  <span className={`state-tag state-${item.state}`}>{stateLabel(item.state, i18n)}</span>
                  {item.regression ? t("explore.cameBack") : ""}
                  {t("explore.caseMeta", { decision: caseLabel(item.case ?? "proposed", i18n).toLocaleLowerCase(i18n.locale), oracle: item.oracle.replace(/_/g, " ") })}
                  {tn("explore.seenIn", item.sessions.length)} · <span className="mono">{item.id}</span>
                </span>
              </button>
              {selected === item.id && chosen ? <FindingDetail finding={chosen} you={findings.data.you} /> : null}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function SeverityBadge({ finding }: { finding: Pick<Finding, "severity" | "proposed_severity"> }) {
  const i18n = useI18n();
  const shown = severityText(finding, i18n);
  return (
    <span className={`severity severity-${shown.level.toLowerCase()}${shown.confirmed ? "" : " severity-proposed"}`} title={shown.confirmed ? i18n.t("explore.severityConfirmed") : i18n.t("explore.severityProposed")}>
      {shown.label}
    </span>
  );
}

const NAME_KEY = "hercules.triage.by";

function savedName(): string {
  try {
    return window.localStorage.getItem(NAME_KEY) ?? "";
  } catch {
    return "";
  }
}

function rememberName(name: string) {
  try {
    window.localStorage.setItem(NAME_KEY, name);
  } catch {
    // a private window: the name is asked again next time
  }
}

interface TriageBody {
  state?: string | null;
  severity?: string | null;
  tracker?: string | null;
  duplicate_of?: string | null;
  case?: CaseDecision | null;
  reason: string;
}

export function FindingDetail({ finding, you }: { finding: Finding; you?: string }) {
  const client = useQueryClient();
  const i18n = useI18n();
  const { t, locale } = i18n;
  const [by, setBy] = useState(() => savedName() || you || "");
  const [pending, setPending] = useState<QuickDecision | null>(null);
  const [quickReason, setQuickReason] = useState("");
  const [quickDuplicate, setQuickDuplicate] = useState("");
  const [nextState, setNextState] = useState("");
  const [severity, setSeverity] = useState("");
  const [reason, setReason] = useState("");
  const [tracker, setTracker] = useState("");
  const [duplicateOf, setDuplicateOf] = useState("");
  const [caseDecision, setCaseDecision] = useState<CaseDecision | "">("");
  const [copied, setCopied] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const ledger = useFindings();
  const summary = findingSummary(finding);
  const others = (ledger.data?.findings ?? [])
    .filter((item) => item.id !== finding.id && item.state !== "duplicate")
    .map((item) => ({ item, same: findingSummary(item) === summary ? 0 : item.oracle === finding.oracle ? 1 : 2 }))
    .sort((a, b) => a.same - b.same)
    .slice(0, 40);
  useEffect(() => {
    setCopied(null);
    setSaved(null);
    setPending(null);
  }, [finding.id]);
  useEffect(() => {
    if (!by && you) setBy(you);
  }, [you, by]);
  const triage = useMutation({
    mutationFn: (body: TriageBody) => {
      rememberName(by.trim());
      return post<Finding>(`/api/explore/findings/${encodeURIComponent(finding.id)}/triage`, { by: by.trim(), state: null, severity: null, tracker: null, duplicate_of: null, case: null, ...body });
    },
    onSuccess: (result) => {
      setNextState("");
      setSeverity("");
      setReason("");
      setTracker("");
      setDuplicateOf("");
      setCaseDecision("");
      setPending(null);
      setQuickReason("");
      setQuickDuplicate("");
      setSaved(t("explore.saved", { state: result?.state ? stateLabel(result.state, i18n) : t("explore.triaged"), decision: caseLabel(result?.case ?? "proposed", i18n).toLocaleLowerCase(locale) }));
      void client.invalidateQueries({ queryKey: ["explore-findings"] });
      void client.invalidateQueries({ queryKey: ["explore"] });
    },
  });
  const copyIssue = async (kind: string) => {
    const issue = await api<{ title: string; body: string }>(`/api/explore/findings/${encodeURIComponent(finding.id)}/issue?tracker=${kind}`);
    try {
      await navigator.clipboard.writeText(`${issue.title}\n\n${issue.body}`);
      setCopied(kind);
    } catch {
      setCopied(null);
    }
  };
  const decide = (choice: QuickDecision) => {
    if (choice.needsReason || !by.trim()) {
      setPending(choice);
      return;
    }
    triage.mutate({ state: choice.state, reason: "" });
  };
  const moves = TRANSITIONS[finding.state] ?? [];
  const needsReason = (NEEDS_REASON.has(nextState) || caseDecision === "rejected") && !reason.trim();
  const nothing = !nextState && !severity && !tracker.trim() && !caseDecision;
  const decision = finding.case ?? "proposed";
  const quickBlocked = !by.trim() || (pending?.needsReason && !quickReason.trim()) || (pending?.id === "duplicate" && !quickDuplicate.trim());
  return (
    <div className="finding-detail panel">
      <div className="decide" role="group" aria-label={t("explore.decideLabel")}>
        <span className="decide-label">{t("explore.decide")}</span>
        {quickDecisions(finding.state, i18n).map((choice) => (
          <button
            key={choice.id}
            type="button"
            className={`button button-small${choice.tone === "primary" ? " button-primary" : ""}${pending?.id === choice.id ? " button-on" : ""}`}
            title={choice.effect}
            disabled={triage.isPending}
            onClick={() => decide(choice)}
          >
            {choice.label}
          </button>
        ))}
        {saved ? (
          <span className="decide-saved" role="status">
            {saved}
          </span>
        ) : null}
      </div>
      {pending ? (
        <form
          className="form decide-confirm"
          onSubmit={(event) => {
            event.preventDefault();
            if (!quickBlocked) triage.mutate({ state: pending.state, reason: quickReason.trim(), duplicate_of: pending.id === "duplicate" ? quickDuplicate.trim() : null });
          }}
        >
          <p className="muted">{pending.effect}</p>
          <div className="field-row">
            {pending.id === "duplicate" ? (
              <Field id={`quick-dup-${finding.id}`} label={t("explore.duplicateOf")} required help={t("explore.duplicateHelp")}>
                <select value={quickDuplicate} onChange={(event) => setQuickDuplicate(event.target.value)} autoFocus>
                  <option value="">{t("explore.chooseOriginal")}</option>
                  {others.map(({ item, same }) => (
                    <option key={item.id} value={item.id}>
                      {same === 0 ? t("explore.sameMessage") : ""}
                      {item.title} ({stateLabel(item.state, i18n)}, {item.id})
                    </option>
                  ))}
                </select>
              </Field>
            ) : null}
            {pending.needsReason ? (
              <Field id={`quick-reason-${finding.id}`} label={t("explore.why")} required help={t("explore.whyHelp")}>
                <input type="text" value={quickReason} onChange={(event) => setQuickReason(event.target.value)} autoFocus={pending.id !== "duplicate"} />
              </Field>
            ) : null}
            <Field id={`quick-by-${finding.id}`} label={t("explore.yourName")} required help={you && by === you ? t("explore.fromGit") : undefined}>
              <input type="text" value={by} onChange={(event) => setBy(event.target.value)} />
            </Field>
          </div>
          <div className="form-actions">
            <button type="button" className="button button-ghost button-small" onClick={() => setPending(null)}>
              {t("common.cancel")}
            </button>
            <button type="submit" className="button button-primary button-small" disabled={Boolean(quickBlocked) || triage.isPending}>
              {pending.label}
            </button>
          </div>
        </form>
      ) : null}
      {triage.isError ? <p className="callout callout-fail">{(triage.error as Error).message}</p> : null}
      <dl className="kv">
        <dt>{t("explore.expected")}</dt>
        <dd>{finding.expected || "–"}</dd>
        <dt>{t("explore.actual")}</dt>
        <dd>{finding.actual || "–"}</dd>
        <dt>{t("explore.reproduced")}</dt>
        <dd>
          {t("explore.reproducedText", { recorded: finding.reproduced_recorded || "–", interpreted: finding.reproduced_interpreted || "–" })}
          {finding.flaky !== "none" ? t("explore.flaky", { flaky: finding.flaky }) : ""}
        </dd>
        <dt>{t("explore.case")}</dt>
        <dd>
          {caseLabel(decision, i18n)}: <span className="mono">{finding.case_path ?? t("explore.notWritten")}</span>
          <span className="muted"> · {caseHelp(decision, i18n)}</span>
        </dd>
        {finding.severity_reason ? (
          <>
            <dt>{t("explore.whySeverity")}</dt>
            <dd>{finding.severity_reason}</dd>
          </>
        ) : null}
        {finding.tracker ? (
          <>
            <dt>{t("explore.tracker")}</dt>
            <dd className="mono">{finding.tracker}</dd>
          </>
        ) : null}
        {finding.run_ids.length ? (
          <>
            <dt>{t("explore.evidence")}</dt>
            <dd className="finding-runs">
              {finding.run_ids.slice(-3).map((runId) => (
                <Link key={runId} href={`/runs/${runId}`} className="mono finding-run">
                  {runId}
                </Link>
              ))}
            </dd>
          </>
        ) : null}
      </dl>
      <h3>{t("explore.stepsToReproduce")}</h3>
      <ol className="finding-steps">
        {finding.steps.map((step, index) => (
          <li key={index}>{step}</li>
        ))}
      </ol>
      <div className="form-actions form-actions-start">
        {(["github", "jira", "linear", "markdown"] as const).map((kind) => (
          <button key={kind} type="button" className="button button-small button-ghost" onClick={() => void copyIssue(kind)}>
            <Icon name="copy" size={13} /> {copied === kind ? t("explore.copied") : t("explore.copyAs", { tracker: kind === "markdown" ? "Markdown" : kind[0].toUpperCase() + kind.slice(1) })}
          </button>
        ))}
      </div>
      <details className="advanced">
        <summary>{t("explore.moreOptions")}</summary>
        <form
          className="form triage-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (by.trim() && !needsReason && !nothing) triage.mutate({ state: nextState || null, severity: severity || null, tracker: tracker.trim() || null, duplicate_of: duplicateOf.trim() || null, case: caseDecision || null, reason: reason.trim() });
          }}
        >
          <div className="field-row">
            <Field id={`triage-state-${finding.id}`} label={t("explore.state")}>
              <select value={nextState} onChange={(event) => setNextState(event.target.value)}>
                <option value="">{t("explore.noChange", { current: stateLabel(finding.state, i18n) })}</option>
                {moves.map((item) => (
                  <option key={item} value={item}>
                    {stateLabel(item, i18n)}
                  </option>
                ))}
              </select>
            </Field>
            <Field id={`triage-severity-${finding.id}`} label={t("explore.severity")} help={finding.severity ? undefined : t("explore.severityHelp", { level: finding.proposed_severity })}>
              <select value={severity} onChange={(event) => setSeverity(event.target.value)}>
                <option value="">{t("explore.noChange", { current: severityText(finding, i18n).label })}</option>
                {["P0", "P1", "P2", "P3"].map((level) => (
                  <option key={level} value={level}>
                    {level}
                  </option>
                ))}
              </select>
            </Field>
            <Field id={`triage-tracker-${finding.id}`} label={t("explore.trackerKey")} help={t("explore.trackerHelp")}>
              <input type="text" value={tracker} placeholder="ACME-123" onChange={(event) => setTracker(event.target.value)} />
            </Field>
            <Field id={`triage-case-${finding.id}`} label={t("explore.case")} help={caseDecision ? caseHelp(caseDecision, i18n) : t("explore.caseHelpDefault")}>
              <select value={caseDecision} onChange={(event) => setCaseDecision(event.target.value as CaseDecision | "")}>
                <option value="">{t("explore.noChange", { current: caseLabel(decision, i18n).toLocaleLowerCase(locale) })}</option>
                {CASE_DECISIONS.filter((item) => item !== decision).map((item) => (
                  <option key={item} value={item}>
                    {caseLabel(item, i18n)}
                  </option>
                ))}
              </select>
            </Field>
            <Field id={`triage-by-${finding.id}`} label={t("explore.yourName")} required>
              <input type="text" value={by} onChange={(event) => setBy(event.target.value)} />
            </Field>
          </div>
          {nextState === "duplicate" ? (
            <Field id={`triage-dup-${finding.id}`} label={t("explore.duplicateId")}>
              <input type="text" value={duplicateOf} onChange={(event) => setDuplicateOf(event.target.value)} />
            </Field>
          ) : null}
          <Field id={`triage-reason-${finding.id}`} label={t("explore.reason")} required={NEEDS_REASON.has(nextState) || caseDecision === "rejected"} error={needsReason ? (caseDecision === "rejected" && !NEEDS_REASON.has(nextState) ? t("explore.reasonRejected") : t("explore.reasonDismissed")) : undefined}>
            <input type="text" value={reason} onChange={(event) => setReason(event.target.value)} />
          </Field>
          <div className="form-actions">
            <button type="submit" className="button button-primary button-small" disabled={!by.trim() || needsReason || nothing || triage.isPending}>
              {t("explore.saveTriage")}
            </button>
          </div>
        </form>
      </details>
      {finding.audit.length ? (
        <details className="advanced">
          <summary>{t("explore.history", { count: finding.audit.length })}</summary>
          <ul className="audit">
            {finding.audit.map((event, index) => (
              <li key={index}>
                {formatTime(event.at, locale)} · {event.by}: {event.field} {event.before ?? "–"} → {event.after ?? "–"}
                {event.reason ? ` (${event.reason})` : ""}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
