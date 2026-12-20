import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState, type KeyboardEvent } from "react";
import { Link, useLocation } from "wouter";
import { ApiCallCard, ApiCalls } from "../components/ApiCalls";
import { ApprovalCard, type Decision } from "../components/ApprovalCard";
import { CloudRunsPanel } from "../components/CloudRunsPanel";
import { DebugToolbar } from "../components/DebugToolbar";
import { DecisionInspector } from "../components/DecisionInspector";
import { ExportDialog } from "../components/ExportDialog";
import { LiveView } from "../components/LiveView";
import { PlanPanel } from "../components/PlanPanel";
import { PlanReview, type PlanDecision } from "../components/PlanReview";
import { QualityPanel } from "../components/QualityPanel";
import { RunOnCloudDialog } from "../components/RunOnCloudDialog";
import { SecurityPanel } from "../components/SecurityPanel";
import { StartRunDialog } from "../components/StartRunDialog";
import { Icon } from "../components/Icon";
import { StatusChip } from "../components/StatusChip";
import { httpCallCount, type HttpCalls } from "../lib/apiCalls";
import { api, evidenceName, evidenceUrl, post, remove } from "../lib/api";
import { agentName, decisionUsage, deleteRunPrompt, engineLabels, formatCost, formatDuration, formatMs, formatTime, runSeconds, shortPath } from "../lib/format";
import type { DebugAction } from "../lib/control";
import { useI18n } from "../lib/i18n";
import { mergeResult, noteText, noticeText, orderedSteps, stepLabel, type ApprovalRequest, type PlannedStep, type TimelineStep } from "../lib/timeline";
import { FINAL_STATUSES, type ApprovalView, type CaseEntry, type CloudRun, type DecisionView, type RerunScope, type RunView, type TestCase } from "../lib/types";
import { useRunTimeline } from "../lib/useRunTimeline";
import { pathUrl } from "../lib/caseTree";
import { isCaseList, isRunCase, isRunView } from "../lib/guards";
import type { PlanView } from "../lib/plan";

type ShotKind = "som" | "plain";

const OPEN_STATUSES: ReadonlySet<string> = new Set(["running", "paused", "needs_approval"]);

function approvalFromView(view: ApprovalView | null | undefined): ApprovalRequest | null {
  if (!view) return null;
  return {
    id: view.id ?? null,
    kind: view.kind ?? "question",
    step: view.step ?? null,
    reason: view.reason ?? "",
    action: view.action ?? null,
    target: view.target ?? null,
    screenshot: view.screenshot ?? null,
    allowEdit: view.allow_edit !== false,
    timeoutS: view.timeout_s ?? null,
  };
}

/** "1st", "2nd", "3rd", "4th", "11th", "22nd" … */
export function ordinal(value: number): string {
  const tens = value % 100;
  const suffix = tens >= 11 && tens <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[value % 10] ?? "th";
  return `${value}${suffix}`;
}

function StepTimeline({ steps, selected, current, onSelect }: { steps: TimelineStep[]; selected: number | null; current: number | null; onSelect: (index: number) => void }) {
  const i18n = useI18n();
  const { t, tn, locale } = i18n;
  const onKey = (event: KeyboardEvent<HTMLOListElement>) => {
    if (selected === null || (event.key !== "ArrowDown" && event.key !== "ArrowUp")) return;
    event.preventDefault();
    const next = Math.min(steps.length, Math.max(1, selected + (event.key === "ArrowDown" ? 1 : -1)));
    onSelect(next);
    (event.currentTarget.querySelector(`[data-step="${next}"]`) as HTMLElement | null)?.focus();
  };
  return (
    <ol className="timeline" aria-label={t("run.tl.label")} onKeyDown={onKey}>
      {steps.map((step) => (
        <li key={step.index} className={`tl-item tl-${step.status}${step.index === current ? " tl-current" : ""}${step.index === selected ? " tl-selected" : ""}`}>
          <button type="button" className="tl-button" data-step={step.index} aria-pressed={step.index === selected} aria-current={step.index === current ? "step" : undefined} onClick={() => onSelect(step.index)}>
            <span className="tl-marker" aria-hidden="true">
              {step.status === "passed" ? <Icon name="check" size={12} /> : step.status === "failed" || step.status === "error" ? <Icon name="cross" size={12} /> : step.index}
            </span>
            <span className="tl-body">
              <span className="tl-action">{stepLabel(step)}</span>
              <span className="tl-meta">
                <StatusChip status={step.status} />
                {step.durationMs !== null ? <span>{formatMs(step.durationMs)}</span> : null}
                {step.decisions > 0 ? <span>{tn("run.tl.decisions", step.decisions)}</span> : null}
                {step.attempts > 0 ? <span>{tn("run.tl.retries", step.attempts)}</span> : null}
                {step.sequence !== null ? <span title={t("run.tl.ranTitle")}>{t("run.tl.ran", { nth: locale === "en" ? ordinal(step.sequence) : String(step.sequence) })}</span> : null}
              </span>
              {step.notes.length ? (
                <span className="tl-notes">
                  {step.notes.map((note) => (
                    <span key={note} className="muted">
                      {noteText(note, i18n)}
                    </span>
                  ))}
                </span>
              ) : null}
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}

function Screenshot({ runId, step, live, liveSeq }: { runId: string; step: TimelineStep | null; live: boolean; liveSeq: number | null }) {
  const { t } = useI18n();
  const [kind, setKind] = useState<ShotKind>("som");
  const shots = step?.screenshots ?? [];
  const som = shots.find((ref) => ref.endsWith("som.jpg"));
  const plain = shots.find((ref) => ref.endsWith("plain.jpg"));
  const ref = kind === "som" ? (som ?? plain) : (plain ?? som);
  const url = ref ? `${evidenceUrl(runId, ref)}${liveSeq !== null ? `?v=${liveSeq}` : ""}` : null;
  return (
    <figure className="shot">
      <figcaption className="shot-head">
        <span>
          {live ? <span className="live-dot" aria-hidden="true" /> : null}
          {live ? t("run.shot.latest") : t("run.shot.title")}
          {step ? <span className="muted">{t("run.shot.ofStep", { step: step.index })}</span> : null}
        </span>
        <span className="segmented segmented-small" role="group" aria-label={t("run.shot.kind")}>
          <button type="button" className={`segment${kind === "som" ? " segment-on" : ""}`} aria-pressed={kind === "som"} onClick={() => setKind("som")} disabled={!som}>
            {t("run.shot.marked")}
          </button>
          <button type="button" className={`segment${kind === "plain" ? " segment-on" : ""}`} aria-pressed={kind === "plain"} onClick={() => setKind("plain")} disabled={!plain}>
            {t("run.shot.plain")}
          </button>
        </span>
      </figcaption>
      {url ? (
        <a href={url} target="_blank" rel="noopener" className="shot-frame" title={t("run.shot.open")}>
          <img src={url} alt={t(kind === "som" ? "run.shot.altMarked" : "run.shot.alt", { step: step?.index ?? "" })} />
        </a>
      ) : (
        <div className="shot-empty">{step?.status === "pending" ? t("run.shot.pending") : step?.status === "skipped" ? t("run.shot.skipped") : t("run.shot.none")}</div>
      )}
    </figure>
  );
}

function EvidenceLinks({ run }: { run: RunView }) {
  const result = run.result;
  const named: Array<[string, string]> = [["run.json", "run.json"]];
  if (result) {
    for (const [label, ref] of Object.entries(result.evidence)) {
      // Only files inside the run directory are served; anything else is not linkable.
      if (ref && (ref.startsWith(`hercules://runs/${run.run_id}/`) || !/^(\/|[a-z]+:)/i.test(ref))) named.push([label.replace("_md", "").replace("_", " "), ref]);
    }
  }
  named.push(["case.json", "case.json"], ["worker.log", "worker.log"]);
  return (
    <ul className="evidence-links">
      {named.map(([label, ref]) => (
        <li key={label}>
          <a href={evidenceUrl(run.run_id, ref)} target="_blank" rel="noopener">
            <Icon name="link" size={13} /> {label}
          </a>
        </li>
      ))}
    </ul>
  );
}

/** The run's browser recording (Playwright's video of the whole session), with a download link. */
function RecordingPanel({ runId, videoRef }: { runId: string; videoRef: string }) {
  const { t } = useI18n();
  const url = evidenceUrl(runId, videoRef);
  return (
    <section className="panel panel-recording" aria-labelledby="recording-title">
      <h2 id="recording-title">{t("run.recording")}</h2>
      <video className="recording" src={url} controls preload="metadata" playsInline>
        {t("run.recordingCannotPlay")} <a href={url}>{t("run.recordingDownloadIt")}</a> {t("run.recordingInstead")}
      </video>
      <p className="recording-meta muted small">
        {t("run.recordingNote")}{" "}
        <a href={url} download={evidenceName(videoRef)}>
          {t("run.recordingDownload", { ext: evidenceName(videoRef).split(".").pop()?.toUpperCase() ?? "" })}
        </a>
      </p>
    </section>
  );
}

export function RunDetailScreen({ runId }: { runId: string }) {
  const i18n = useI18n();
  const { t, locale } = i18n;
  const client = useQueryClient();
  const [, navigate] = useLocation();
  const [pinned, setPinned] = useState<number | null>(null);
  const [exporting, setExporting] = useState(false);
  const [cloudDialog, setCloudDialog] = useState(false);
  const [newCloudRun, setNewCloudRun] = useState<string | null>(null);
  const [rerunScope, setRerunScope] = useState<RerunScope | null>(null);
  const [tab, setTabState] = useState<"run" | "plan" | "api">("run");
  // Panels fade in only after a switch, not when the page first loads.
  const [tabSwitched, setTabSwitched] = useState(false);
  const setTab = useCallback((next: "run" | "plan" | "api") => {
    setTabSwitched(true);
    setTabState(next);
  }, []);
  const tabIn = tabSwitched ? " run-tab-in" : "";
  const [apiCall, setApiCall] = useState<number | null>(null);
  const run = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api<RunView>(`/api/runs/${encodeURIComponent(runId)}`, { guard: isRunView }),
    refetchInterval: (query) => (query.state.data && FINAL_STATUSES.has(query.state.data.status) ? false : 2500),
  });
  const caseQuery = useQuery({
    queryKey: ["run-case", runId],
    queryFn: () => api<{ test_case: TestCase; source?: { kind?: string; path?: string } | null }>(`/api/runs/${encodeURIComponent(runId)}/case`, { guard: isRunCase }),
    staleTime: Infinity,
  });
  const savedCases = useQuery({ queryKey: ["cases"], queryFn: () => api<{ cases: CaseEntry[] }>("/api/cases", { guard: isCaseList }) });
  const sourcePath = caseQuery.data?.source?.kind === "case_path" ? caseQuery.data.source.path : undefined;
  const sameId = (savedCases.data?.cases ?? []).filter((entry) => entry.valid && entry.id === caseQuery.data?.test_case.id);
  const savedCase = sourcePath ? savedCases.data?.cases.find((entry) => entry.path === sourcePath) : sameId.length === 1 ? sameId[0] : undefined;
  const plan: PlannedStep[] | undefined = caseQuery.isPending ? undefined : (caseQuery.data?.test_case.steps ?? []);
  const onFinished = useCallback(() => {
    void client.invalidateQueries({ queryKey: ["run", runId] });
    void client.invalidateQueries({ queryKey: ["runs"] });
  }, [client, runId]);
  const finished = run.data ? FINAL_STATUSES.has(run.data.status) : false;
  const { timeline: live, streamError } = useRunTimeline(runId, plan, onFinished, finished);
  const timeline = useMemo(() => (run.data?.result ? mergeResult(live, run.data.result) : live), [live, run.data?.result]);
  const steps = useMemo(() => orderedSteps(timeline), [timeline]);

  const following = pinned === null;
  const failedStep = steps.find((step) => step.status === "failed" || step.status === "error");
  const selectedIndex = pinned ?? timeline.currentStep ?? timeline.latestScreenshot?.step ?? (finished ? (failedStep?.index ?? steps.at(-1)?.index) : null) ?? (steps.length ? 1 : null);
  const selected = steps.find((step) => step.index === selectedIndex) ?? null;
  const decisionCount = selected?.decisions ?? 0;
  const decisions = useQuery({
    queryKey: ["decisions", runId, selectedIndex, decisionCount],
    queryFn: () => api<{ decisions: DecisionView[] }>(`/api/runs/${encodeURIComponent(runId)}/steps/${selectedIndex}/decisions`),
    enabled: selectedIndex !== null && selected?.status !== "pending",
    placeholderData: (previous) => previous,
  });

  const act = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) => post<RunView>(`/api/runs/${encodeURIComponent(runId)}/${path}`, body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["run", runId] });
      void client.invalidateQueries({ queryKey: ["runs"] });
    },
  });
  const drop = useMutation({
    mutationFn: () => remove<{ run_id: string; removed: boolean }>(`/api/runs/${encodeURIComponent(runId)}`),
    onSuccess: () => {
      client.removeQueries({ queryKey: ["run", runId] });
      void client.invalidateQueries({ queryKey: ["runs"] });
      navigate("/runs");
    },
  });
  const debug = useMutation({
    mutationFn: (action: DebugAction) => post<RunView>(`/api/runs/${encodeURIComponent(runId)}/control`, { action }),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["run", runId] }),
  });
  const decide = useMutation({
    mutationFn: ({ decision, stepText, approvalId }: { decision: Decision; stepText?: string; approvalId?: string | null }) =>
      post<RunView>(`/api/runs/${encodeURIComponent(runId)}/approve`, {
        decision,
        ...(decision === "edit" ? { step_text: stepText } : {}),
        // Names the question being answered, so a stale answer cannot settle a newer one.
        ...(approvalId ? { approval_id: approvalId } : {}),
      }),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["run", runId] }),
  });
  const runStatus = run.data?.status;
  // Refetched as API steps write their http.json and later steps check or save from the response.
  const httpCount = httpCallCount(steps);
  const stepsDone = steps.filter((step) => step.status !== "pending" && step.status !== "running").length;
  const httpQuery = useQuery({
    queryKey: ["http", runId, httpCount, stepsDone, finished],
    queryFn: () => api<HttpCalls>(`/api/runs/${encodeURIComponent(runId)}/http`),
    enabled: httpCount > 0,
    placeholderData: (previous) => previous,
  });
  const httpCalls = httpQuery.data?.calls ?? [];
  const httpFailed = httpCalls.some((call) => !call.response || (call.response.status ?? 0) >= 400 || call.checks.some((check) => check.verdict === "failed"));
  const planQuery = useQuery({
    queryKey: ["plan", runId, runStatus],
    queryFn: () => api<PlanView>(`/api/runs/${encodeURIComponent(runId)}/plan`),
    enabled: tab === "plan" || runStatus === "needs_plan_approval",
    retry: false,
  });
  const decidePlan = useMutation({
    mutationFn: (decision: PlanDecision) => post<RunView>(`/api/runs/${encodeURIComponent(runId)}/approve`, decision),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["run", runId] });
      void client.invalidateQueries({ queryKey: ["plan", runId] });
    },
  });
  const debugMutate = debug.mutate;
  const onDebug = useCallback((action: DebugAction) => debugMutate(action), [debugMutate]);

  if (run.isError) {
    return (
      <section className="page">
        <p className="crumbs">
          <Link href="/runs">{t("nav.runs")}</Link>
        </p>
        <p className="callout callout-fail">{t("run.loadError", { id: runId, message: (run.error as Error).message })}</p>
      </section>
    );
  }
  const view = run.data;
  const result = view?.result;
  const decider = result ? decisionUsage(result, i18n) : null;
  // Only a recording inside the run's directory is served.
  const video = result?.evidence.video;
  const videoRef = video && (video.startsWith(`hercules://runs/${runId}/`) || !/^(\/|[a-z]+:)/i.test(video)) ? video : null;
  const liveShot = following && !finished && timeline.latestScreenshot ? timeline.latestScreenshot : null;
  const shotStep = liveShot ? (steps.find((step) => step.index === liveShot.step) ?? selected) : selected;
  const status = view ? (timeline.runStatus && !finished ? timeline.runStatus : view.status) : null;
  const isDraft = view?.status === "needs_approval" && Boolean(view.draft_steps);
  const open = status !== null && OPEN_STATUSES.has(status) && !isDraft;
  const approval = status === "needs_approval" && !isDraft ? (timeline.control.approval ?? approvalFromView(view?.approval)) : null;
  const pausedAt = status === "paused" ? (timeline.control.paused ?? (view?.paused ? { step: view.paused.step ?? null, where: view.paused.where ?? null, action: view.paused.action ?? null } : null)) : null;
  const canRunOnCloud = finished && view?.status === "passed" && Boolean(result?.automation);
  const native = Boolean(result?.automation?.app);
  const onCloudStarted = (started: CloudRun) => {
    setCloudDialog(false);
    setNewCloudRun(started.id);
    client.setQueryData<{ cloud_runs: CloudRun[] }>(["cloud-runs", runId], (old) => ({ cloud_runs: [started, ...(old?.cloud_runs ?? []).filter((item) => item.id !== started.id)] }));
    void client.invalidateQueries({ queryKey: ["cloud-runs", runId] });
  };
  const stepCall = selected ? (httpCalls.find((call) => call.step === selected.index) ?? httpCalls.find((call) => call.used_by.includes(selected.index))) : undefined;
  // The call card stands in for the step's http.json link.
  const stepEvidence = selected ? selected.evidence.filter((ref) => !(stepCall && ref.endsWith("/http.json"))) : [];
  const approvalStep = approval?.step ? steps.find((step) => step.index === approval.step) : undefined;
  const engines = view ? engineLabels(view, i18n) : null;

  return (
    <section className="page page-run" aria-labelledby="run-title">
      <p className="crumbs">
        <Link href="/runs">{t("nav.runs")}</Link> <Icon name="chevron" size={12} /> <span className="mono">{runId}</span>
      </p>
      <header className="run-head">
        <div className="run-head-main">
          <h1 id="run-title">{view?.title ?? view?.case_id ?? runId}</h1>
          <div className="run-chips">
            {status ? <StatusChip status={status} /> : null}
            {engines ? (
              <span className={`tag tag-labelled tag-${engines.mode}`} title={engines.requested ? t("run.modeAsked", { requested: engines.requested, mode: engines.mode }) : undefined}>
                <span className="tag-key">{t("run.mode")}</span> {engines.mode}
                {engines.requested ? <span className="muted">{t("run.modeFrom", { requested: engines.requested })}</span> : null}
              </span>
            ) : null}
            {engines ? (
              <span className={`tag tag-labelled${engines.deciderKnown ? "" : " tag-pending"}`}>
                <span className="tag-key">{t("run.decider")}</span> {engines.decider}
              </span>
            ) : null}
            <span className="tag">{t("run.egress", { policy: result?.engines.egress ?? view?.egress ?? t("run.egressDefault") })}</span>
            {result?.engines.llm ? <span className="tag mono">{result.engines.llm}</span> : null}
          </div>
        </div>
        <div className="run-actions">
          {savedCase ? (
            <Link href={`/cases/${pathUrl(savedCase.name)}`} className="button" title={t("run.editCaseTitle", { name: savedCase.name })}>
              <Icon name="cases" size={13} /> {t("run.editCase")}
            </Link>
          ) : null}
          {isDraft ? (
            <>
              <button type="button" className="button button-primary" onClick={() => act.mutate({ path: "approve" })} disabled={act.isPending}>
                <Icon name="check" size={14} /> {t("run.approveRun")}
              </button>
              <button type="button" className="button button-ghost" onClick={() => act.mutate({ path: "approve", body: { decision: "reject" } })} disabled={act.isPending}>
                {t("run.reject")}
              </button>
            </>
          ) : null}
          {view?.resumable ? (
            <button type="button" className="button button-primary" onClick={() => act.mutate({ path: "resume" })} disabled={act.isPending} title={t("run.resumeTitle")}>
              <Icon name="play" size={13} /> {t("run.resume")}
            </button>
          ) : null}
          {view && !finished ? (
            <button type="button" className="button button-danger" onClick={() => act.mutate({ path: "cancel" })} disabled={act.isPending}>
              <Icon name="stop" size={13} /> {t("run.cancel")}
            </button>
          ) : null}
          {finished && view?.status === "passed" && result?.automation ? (
            <button type="button" className="button" onClick={() => setExporting(true)} title={t("run.exportTitle")}>
              <Icon name="copy" size={13} /> {t("run.export")}
            </button>
          ) : null}
          {canRunOnCloud ? (
            <button type="button" className="button" onClick={() => setCloudDialog(true)} title={t("run.cloudTitle")}>
              <Icon name="cloud" size={14} /> {t("run.cloud")}
            </button>
          ) : null}
          {finished ? (
            <>
              <button type="button" className="button" onClick={() => setRerunScope("whole")} disabled={act.isPending} title={t("runs.rerunTitle")}>
                <Icon name="rerun" size={14} /> {t("runs.rerun")}
              </button>
              <button type="button" className="button button-ghost" onClick={() => setRerunScope("failed_only")} disabled={act.isPending || view?.status === "passed"} title={t("run.rerunFailedTitle")}>
                {t("run.rerunFailed")}
              </button>
              <button
                type="button"
                className="button button-danger"
                onClick={() => {
                  if (window.confirm(deleteRunPrompt(runId, i18n))) drop.mutate();
                }}
                disabled={drop.isPending}
              >
                {t("run.delete")}
              </button>
            </>
          ) : null}
        </div>
      </header>

      {view ? (
        <dl className="run-facts">
          <div>
            <dt>{t("run.fact.started")}</dt>
            <dd>{formatTime(view.started_at ?? view.created_at, locale)}</dd>
          </div>
          <div>
            <dt>{t("dash.col.duration")}</dt>
            <dd>{formatDuration(runSeconds(view))}</dd>
          </div>
          <div>
            <dt>{t("run.fact.steps")}</dt>
            <dd>{t("run.fact.stepsPassed", { passed: steps.filter((step) => step.status === "passed").length, total: timeline.totalSteps ?? view.total_steps ?? "?" })}</dd>
          </div>
          <div>
            <dt>{t("run.fact.assertions")}</dt>
            <dd>{result ? t("run.fact.stepsPassed", { passed: result.assertions.passed, total: result.assertions.total }) : "–"}</dd>
          </div>
          <div>
            <dt>{t("runs.col.cost")}</dt>
            <dd>{formatCost(result?.cost.usd)}</dd>
          </div>
          <div>
            <dt>{t("run.fact.tokens")}</dt>
            <dd>{result ? t("run.fact.tokensValue", { in: result.cost.tokens_in.toLocaleString(locale), out: result.cost.tokens_out.toLocaleString(locale) }) : "–"}</dd>
          </div>
          {decider ? (
            <div>
              <dt>{decider.engine}</dt>
              <dd title={decider.tokens === null ? undefined : t("run.fact.deciderTitle", { calls: decider.calls, engine: decider.engine })}>
                {decider.text}
              </dd>
            </div>
          ) : null}
          {view.started_by === "agent" ? (
            <div>
              <dt>{t("run.fact.startedBy")}</dt>
              <dd>{agentName(view.agent, t("notify.agent"))}</dd>
            </div>
          ) : null}
          {view.parent_run_id ? (
            <div>
              <dt>{t("run.fact.rerunOf")}</dt>
              <dd>
                <Link href={`/runs/${view.parent_run_id}`} className="mono">
                  {view.parent_run_id}
                </Link>
              </dd>
            </div>
          ) : null}
        </dl>
      ) : (
        <p className="muted">{t("run.loading")}</p>
      )}

      {exporting ? <ExportDialog runId={runId} native={native} onClose={() => setExporting(false)} /> : null}
      {cloudDialog ? <RunOnCloudDialog runId={runId} native={native} onClose={() => setCloudDialog(false)} onStarted={onCloudStarted} /> : null}
      {rerunScope && view ? (
        <StartRunDialog
          rerun={{ run: view, scope: rerunScope }}
          onClose={() => setRerunScope(null)}
          onStarted={(newRunId) => {
            setRerunScope(null);
            void client.invalidateQueries({ queryKey: ["runs"] });
            navigate(`/runs/${newRunId}`);
          }}
        />
      ) : null}
      {act.error ? <p className="callout callout-fail" role="alert">{(act.error as Error).message}</p> : null}
      {drop.error ? <p className="callout callout-fail" role="alert">{(drop.error as Error).message}</p> : null}
      {view?.reason && view.status !== "passed" ? (
        <p className={`callout ${view.status === "cancelled" ? "callout-note" : "callout-fail"}`}>
          <Icon name="alert" size={14} /> {view.reason}
        </p>
      ) : null}
      {timeline.errors.length > 0 && !view?.reason ? <p className="callout callout-fail">{timeline.errors.at(-1)}</p> : null}
      {result?.failure ? (
        <p className="callout callout-note">
          {t("run.classified")} <strong>{result.failure.category.replace("_", " ")}</strong> ({Math.round(result.failure.confidence * 100)}%){result.failure.signals.length ? `: ${result.failure.signals.join(", ")}` : ""}
        </p>
      ) : null}
      {result?.hints.length ? (
        <ul className="hints">
          {result.hints.map((hint) => (
            <li key={hint}>{hint}</li>
          ))}
        </ul>
      ) : null}

      {status === "needs_plan_approval" ? (
        <PlanReview view={planQuery.data} busy={decidePlan.isPending} error={decidePlan.error ? (decidePlan.error as Error).message : null} onDecide={(decision) => decidePlan.mutate(decision)} />
      ) : null}

      {approval ? (
        <ApprovalCard
          runId={runId}
          approval={approval}
          stepText={approvalStep?.action ?? approval.action ?? ""}
          busy={decide.isPending}
          error={decide.error ? (decide.error as Error).message : null}
          onDecide={(decision, stepText) => decide.mutate({ decision, stepText, approvalId: approval.id })}
        />
      ) : null}

      {open && status ? (
        <section className="panel panel-live" aria-labelledby="live-title">
          <div className="panel-head">
            <h2 id="live-title">{t("run.live")}</h2>
            {timeline.control.notice ? <span className="muted small">{noticeText(timeline.control.notice, i18n)}</span> : null}
          </div>
          <DebugToolbar status={status} pausedAt={pausedAt} busy={debug.isPending} onAction={onDebug} />
          {streamError ? (
            <p className="callout callout-fail" role="alert">
              {streamError}
            </p>
          ) : null}
          {debug.error ? (
            <p className="callout callout-fail" role="alert">
              {(debug.error as Error).message}
            </p>
          ) : null}
          <LiveView runId={runId} active={open} paused={status === "paused"} fallbackRef={timeline.latestScreenshot?.ref ?? null} lastInput={timeline.control.lastInput} />
        </section>
      ) : null}

      {!open && videoRef ? <RecordingPanel runId={runId} videoRef={videoRef} /> : null}

      {isDraft && view?.draft_steps ? (
        <div className="draft">
          <h2>{t("run.drafted")}</h2>
          <ol>
            {view.draft_steps.map((step, offset) => (
              <li key={offset}>{step}</li>
            ))}
          </ol>
        </div>
      ) : null}

      {finished ? <CloudRunsPanel runId={runId} highlight={newCloudRun} onRunOnCloud={canRunOnCloud ? () => setCloudDialog(true) : undefined} /> : null}

      <div className="segmented run-tabs" role="tablist" aria-label={t("run.views")}>
        <button type="button" role="tab" id="tab-run" aria-selected={tab === "run"} aria-controls="panel-run" className={`segment${tab === "run" ? " segment-on" : ""}`} onClick={() => setTab("run")}>
          {t("run.tab.steps")}
        </button>
        <button type="button" role="tab" id="tab-plan" aria-selected={tab === "plan"} aria-controls="panel-plan" className={`segment${tab === "plan" ? " segment-on" : ""}`} onClick={() => setTab("plan")}>
          {t("run.tab.plan")}
          {result?.plan ? (
            <span className="muted small">
              {" "}
              {t("run.tab.criteria", { passed: result.plan.passed, total: result.plan.criteria })}
              {result.plan.amendments ? t("run.tab.amended", { count: result.plan.amendments }) : ""}
              {result.plan.lint_errors + result.plan.lint_warnings ? t("run.tab.lint", { count: result.plan.lint_errors + result.plan.lint_warnings }) : ""}
            </span>
          ) : null}
        </button>
        {httpCount > 0 ? (
          <button type="button" role="tab" id="tab-api" aria-selected={tab === "api"} aria-controls="panel-api" className={`segment${tab === "api" ? " segment-on" : ""}`} onClick={() => setTab("api")}>
            {t("run.tab.api")} <span className={`segment-count${httpFailed ? " api-count-failed" : ""}`}>{httpCalls.length || httpCount}</span>
          </button>
        ) : null}
      </div>

      {tab === "api" ? (
        <section id="panel-api" className={tabIn.trim() || undefined} role="tabpanel" aria-labelledby="tab-api">
          {httpQuery.data ? (
            <ApiCalls
              runId={runId}
              calls={httpCalls}
              more={httpQuery.data.more}
              selected={apiCall}
              onSelect={setApiCall}
              onStep={(step) => {
                setPinned(step);
                setTab("run");
              }}
            />
          ) : httpQuery.isError ? (
            <p className="callout callout-fail">{t("run.apiError", { message: (httpQuery.error as Error).message })}</p>
          ) : (
            <p className="muted">{t("run.apiLoading")}</p>
          )}
        </section>
      ) : null}

      {tab === "plan" ? (
        <section className={`panel panel-plan${tabIn}`} id="panel-plan" role="tabpanel" aria-labelledby="tab-plan">
          {planQuery.data ? (
            <PlanPanel plan={planQuery.data.plan} stepStatus={Object.fromEntries(steps.map((step) => [step.index, step.status]))} />
          ) : planQuery.isError ? (
            <p className="muted">{(planQuery.error as Error).message}</p>
          ) : (
            <p className="muted">{t("run.planLoading")}</p>
          )}
        </section>
      ) : null}

      <div className={`run-grid${tabIn}`} id="panel-run" role="tabpanel" aria-labelledby="tab-run" hidden={tab !== "run"}>
        <div className="panel panel-timeline">
          <div className="panel-head">
            <h2>{t("run.tab.steps")}</h2>
            {!following ? (
              <button type="button" className="link-button" onClick={() => setPinned(null)}>
                {!finished ? t("run.followLive") : failedStep ? t("run.backToFailing") : t("run.backToLast")}
              </button>
            ) : !finished ? (
              <span className="muted small">
                <span className="live-dot" aria-hidden="true" /> {t("run.following")}
              </span>
            ) : null}
          </div>
          {steps.length ? <StepTimeline steps={steps} selected={selectedIndex} current={timeline.currentStep} onSelect={setPinned} /> : <p className="muted">{t("run.waitingStart")}</p>}
        </div>

        <div className="panel panel-step">
          {selected ? (
            <>
              <div className="panel-head">
                <h2>
                  {t("run.step", { step: selected.index })} <StatusChip status={selected.status} />
                </h2>
                {selected.durationMs !== null ? <span className="muted">{formatMs(selected.durationMs)}</span> : null}
              </div>
              <p className="step-action">{stepLabel(selected)}</p>
              <div className="compare">
                <div className="compare-col">
                  <h3>{t("run.expected")}</h3>
                  <p>{selected.expected ?? <span className="muted">{t("run.noExpectation")}</span>}</p>
                </div>
                <div className={`compare-col${selected.status === "failed" ? " compare-bad" : ""}`}>
                  <h3>{t("run.actual")}</h3>
                  <p>{selected.actual ?? <span className="muted">{selected.status === "passed" ? t("run.asExpected") : selected.status === "pending" ? t("run.notRunYet") : selected.status === "skipped" ? t("run.didNotRun") : "–"}</span>}</p>
                </div>
              </div>
              {stepCall && !liveShot && !shotStep?.screenshots.length ? null : <Screenshot runId={runId} step={shotStep} live={liveShot !== null} liveSeq={liveShot?.seq ?? null} />}
              {stepCall ? (
                <ApiCallCard
                  call={stepCall}
                  step={selected.index}
                  onOpen={() => {
                    setApiCall(stepCall.step);
                    setTab("api");
                  }}
                />
              ) : null}
              {stepEvidence.length ? (
                <ul className="evidence-links evidence-step">
                  {stepEvidence.map((ref) => (
                    <li key={ref}>
                      <a href={evidenceUrl(runId, ref)} target="_blank" rel="noopener">
                        <Icon name={/\.(jpe?g|png)$/.test(ref) ? "image" : "link"} size={13} /> {evidenceName(ref)}
                      </a>
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          ) : (
            <p className="muted">{t("run.selectStep")}</p>
          )}
        </div>

        <div className="panel panel-decisions">
          <div className="panel-head">
            <h2>{t("run.inspector")}</h2>
            {selected ? <span className="muted">{t("run.stepLower", { step: selected.index })}</span> : null}
          </div>
          <DecisionInspector decisions={decisions.data?.decisions} loading={decisions.isFetching} error={decisions.isError ? (decisions.error as Error).message : null} />
        </div>
      </div>

      {result?.quality && result.quality.pages.length > 0 ? <QualityPanel runId={runId} quality={result.quality} /> : null}

      {result?.security && result.security.scans.length > 0 ? <SecurityPanel runId={runId} security={result.security} /> : null}

      {view ? (
        <section className="panel panel-evidence" aria-labelledby="evidence-title">
          <h2 id="evidence-title">{t("run.evidence")}</h2>
          <EvidenceLinks run={view} />
          <p className="muted small mono" title={view.run_dir}>{shortPath(view.run_dir)}</p>
        </section>
      ) : null}
    </section>
  );
}
