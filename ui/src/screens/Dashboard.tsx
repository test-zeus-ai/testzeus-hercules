import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useLocation } from "wouter";
import { Icon, type IconName } from "../components/Icon";
import { StartRunDialog } from "../components/StartRunDialog";
import { StatusChip } from "../components/StatusChip";
import { api } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { chartMax, dayLabel, dayTitle, durationDelta, greeting, passRateDelta, relativeTime, runsDelta, type Delta } from "../lib/dashboard";
import { formatCost, formatDuration, formatPercent, runMode, runSeconds } from "../lib/format";
import { isCaseList, isCloudsReport, isDashboardReport, isModelsReport, isRunList } from "../lib/guards";
import { FINAL_STATUSES, type Environment, type Health, type RunView } from "../lib/types";
import { ACTIVE_POLL_MS, IDLE_POLL_MS } from "./Runs";

const RECENT = 6;

function timeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

const runList = (query: string) => () => api<{ runs: RunView[] }>(`/api/runs?${query}`, { guard: isRunList });

function Stat({ label, value, delta }: { label: string; value: string; delta: Delta }) {
  return (
    <div className="panel dash-stat">
      <span className="dash-label">{label}</span>
      <span className="dash-stat-value">{value}</span>
      <span className={`dash-delta dash-delta-${delta.tone}`}>{delta.text}</span>
    </div>
  );
}

function SetupCard({ href, icon, label, value, detail }: { href: string; icon: IconName; label: string; value: string; detail: string }) {
  return (
    <Link href={href} className="panel dash-setup">
      <span className="dash-setup-label">
        <Icon name={icon} size={15} /> {label}
      </span>
      <span className="dash-setup-value">{value}</span>
      <span className="dash-setup-detail">{detail}</span>
    </Link>
  );
}

/** The home page: what needs the tester, the last week at a glance, what runs now, recent runs and the setup. */
export function DashboardScreen() {
  const [, navigate] = useLocation();
  const client = useQueryClient();
  const i18n = useI18n();
  const { t, tn } = i18n;
  const [starting, setStarting] = useState(false);
  const health = useQuery({ queryKey: ["health"], queryFn: () => api<Health>("/api/health"), refetchInterval: 15000 });
  const recent = useQuery({
    queryKey: ["runs", "dashboard"],
    queryFn: runList("limit=50"),
    refetchInterval: (query) => (query.state.data?.runs.some((run) => !FINAL_STATUSES.has(run.status)) ? ACTIVE_POLL_MS : IDLE_POLL_MS),
  });
  const approvals = useQuery({ queryKey: ["runs", "needs_approval"], queryFn: runList("status=needs_approval&limit=20"), refetchInterval: IDLE_POLL_MS });
  const plans = useQuery({ queryKey: ["runs", "needs_plan_approval"], queryFn: runList("status=needs_plan_approval&limit=20"), refetchInterval: IDLE_POLL_MS });
  const report = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api(`/api/dashboard?days=7&tz=${encodeURIComponent(timeZone())}`, { guard: isDashboardReport }),
    refetchInterval: IDLE_POLL_MS * 3,
  });
  const cases = useQuery({ queryKey: ["cases"], queryFn: () => api("/api/cases", { guard: isCaseList }) });
  const envs = useQuery({ queryKey: ["environments"], queryFn: () => api<{ environments: Environment[] }>("/api/environments") });
  const models = useQuery({ queryKey: ["models", false], queryFn: () => api("/api/models", { guard: isModelsReport }) });
  const clouds = useQuery({ queryKey: ["clouds"], queryFn: () => api("/api/clouds", { guard: isCloudsReport }) });

  const runs = recent.data?.runs ?? [];
  const waiting = [...(approvals.data?.runs ?? []), ...(plans.data?.runs ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at));
  const running = runs.filter((run) => run.status === "running" || run.status === "paused");
  const queued = runs.filter((run) => run.status === "queued").reverse();
  const latest = runs.slice(0, RECENT);
  const data = report.data;
  const fresh = recent.isSuccess && !runs.length;
  const user = health.data?.user;
  const project = health.data?.project_dir.split("/").pop();

  const caseList = cases.data?.cases ?? [];
  const drafts = caseList.filter((entry) => entry.status === "draft").length;
  const envList = envs.data?.environments ?? [];
  const native = envList.filter((env) => env.mobile || env.desktop).length;
  const connected = (clouds.data?.clouds ?? []).filter((cloud) => cloud.connected);
  const hybrid = models.data?.modes.hybrid;

  return (
    <section className="page dash" aria-labelledby="dash-title">
      <header className="page-head dash-head">
        <div>
          <h1 id="dash-title">
            {greeting(new Date(), i18n)}
            {user ? `, ${user}` : ""}
          </h1>
          <p className="page-sub">
            {project ?? t("dash.thisProject")}
            {health.data ? (
              <>
                <span className="dash-dot"> · </span>
                {tn("dash.atATime", health.data.parallel_runs)}
                {health.data.egress_policy ? (
                  <>
                    <span className="dash-dot"> · </span>{t("dash.egress", { policy: health.data.egress_policy })}
                  </>
                ) : null}
              </>
            ) : null}
          </p>
        </div>
        <div className="dash-actions">
          <Link href="/explore" className="button">
            <Icon name="compass" size={14} /> {t("dash.explore")}
          </Link>
          <button type="button" className="button button-primary" onClick={() => setStarting(true)}>
            <Icon name="play" size={13} /> {t("dash.start")}
          </button>
        </div>
      </header>

      {waiting.length ? (
        <section className="panel dash-waiting" aria-labelledby="dash-waiting-title">
          <div className="dash-waiting-head">
            <h2 id="dash-waiting-title">
              <span className="dash-count">{waiting.length}</span> {t("dash.waiting")}
            </h2>
            <span className="small muted">{t("dash.waitingNote")}</span>
          </div>
          <ul className="dash-waiting-list">
            {waiting.map((run) => (
              <li key={run.run_id}>
                <span className="dash-kind">{run.status === "needs_plan_approval" ? t("dash.kind.plan") : t("dash.kind.approval")}</span>
                <Link href={`/runs/${run.run_id}`} className="dash-waiting-title">
                  {run.title ?? run.case_id ?? run.run_id}
                </Link>
                <span className="dash-waiting-detail">
                  {run.status === "needs_plan_approval"
                    ? t("dash.planReady")
                    : run.approval?.reason ?? run.approval?.action ?? (run.approval?.step ? t("dash.stepAsks", { step: run.approval.step }) : t("dash.asks"))}
                </span>
                <span className="small muted">{relativeTime(run.created_at, Date.now(), i18n)}</span>
                <Link href={`/runs/${run.run_id}`} className="button button-small">
                  {t("common.review")}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {fresh ? (
        <section className="panel dash-start" aria-labelledby="dash-start-title">
          <h2 id="dash-start-title">{t("dash.getStarted")}</h2>
          <ol className="dash-steps">
            <li>
              <Link href="/cases">
                <Icon name="cases" size={16} /> {t("dash.step.case")}
              </Link>
              <span className="small muted">{t("dash.step.caseNote")}</span>
            </li>
            <li>
              <Link href="/environments">
                <Icon name="envs" size={16} /> {t("dash.step.env")}
              </Link>
              <span className="small muted">{t("dash.step.envNote")}</span>
            </li>
            <li>
              <button type="button" className="link-button" onClick={() => setStarting(true)}>
                <Icon name="play" size={14} /> {t("dash.step.run")}
              </button>
              <span className="small muted">{t("dash.step.runNote")}</span>
            </li>
          </ol>
        </section>
      ) : (
        <>
          <section className="dash-stats" aria-label={t("dash.lastDays", { days: data?.days ?? 7 })}>
            {data ? (
              <>
                <Stat label={t("dash.stat.runs", { days: data.days })} value={String(data.current.runs)} delta={runsDelta(data.current, data.previous, data.days, i18n)} />
                <Stat label={t("dash.stat.passRate")} value={formatPercent(data.current.pass_rate)} delta={passRateDelta(data.current, data.previous, i18n)} />
                <Stat label={t("dash.stat.duration")} value={formatDuration(data.current.median_duration_s)} delta={durationDelta(data.current, data.previous, i18n)} />
                <Stat
                  label={t("dash.stat.cost")}
                  value={formatCost(data.current.cost_usd)}
                  delta={{ text: data.current.costed_runs ? t("dash.stat.perRun", { cost: formatCost((data.current.cost_usd ?? 0) / data.current.costed_runs) }) : t("dash.stat.noCost"), tone: "flat" }}
                />
              </>
            ) : report.isError ? (
              <p className="callout callout-fail">{t("dash.numbersError", { message: (report.error as Error).message })}</p>
            ) : (
              <p className="muted">{t("common.loading")}</p>
            )}
          </section>

          <div className="dash-middle">
            <section className="panel dash-chart" aria-labelledby="dash-chart-title">
              <div className="dash-section-head">
                <h2 id="dash-chart-title">
                  {t("dash.chart")} <span className="muted">{t("dash.chartSpan")}</span>
                </h2>
                <ul className="dash-legend" aria-hidden="true">
                  <li>
                    <span className="dash-swatch dash-pass" /> {t("dash.legend.passed")}
                  </li>
                  <li>
                    <span className="dash-swatch dash-fail" /> {t("dash.legend.failed")}
                  </li>
                  <li>
                    <span className="dash-swatch dash-other" /> {t("dash.legend.other")}
                  </li>
                </ul>
              </div>
              {data ? (
                <>
                  <ol className="dash-bars" aria-label={t("dash.chartLabel")}>
                    {data.daily.map((day) => {
                      const max = chartMax(data.daily);
                      return (
                        <li key={day.date} title={dayTitle(day, i18n)} aria-label={dayTitle(day, i18n)}>
                          <span className="dash-bar dash-other" style={{ height: `${(day.other / max) * 100}%` }} />
                          <span className="dash-bar dash-fail" style={{ height: `${(day.failed / max) * 100}%` }} />
                          <span className="dash-bar dash-pass" style={{ height: `${(day.passed / max) * 100}%` }} />
                        </li>
                      );
                    })}
                  </ol>
                  <ol className="dash-days" aria-hidden="true">
                    {data.daily.map((day) => (
                      <li key={day.date}>{dayLabel(day.date, i18n)}</li>
                    ))}
                  </ol>
                </>
              ) : null}
            </section>

            <section className="panel dash-now" aria-labelledby="dash-now-title">
              <h2 id="dash-now-title">{t("dash.now")}</h2>
              {running.length ? (
                running.map((run) => (
                  <Link key={run.run_id} href={`/runs/${run.run_id}`} className="dash-live">
                    <span className="dash-live-head">
                      <span className={`dash-live-dot${run.status === "paused" ? " dash-live-paused" : ""}`} aria-hidden="true" />
                      <span className="dash-live-title" title={run.title ?? run.case_id ?? run.run_id}>
                        {run.title ?? run.case_id ?? run.run_id}
                      </span>
                      <span className="mono small">
                        {run.current_step ?? run.steps_done}/{run.total_steps ?? "?"}
                      </span>
                    </span>
                    <span className="dash-progress" aria-hidden="true">
                      <span style={{ width: `${run.total_steps ? Math.min(100, ((run.current_step ?? run.steps_done) / run.total_steps) * 100) : 0}%` }} />
                    </span>
                    <span className="small muted">{run.status === "paused" ? t("dash.paused") : (run.current_action ?? t("dash.starting"))}</span>
                  </Link>
                ))
              ) : (
                <p className="muted dash-idle">{t("dash.idle")}</p>
              )}
              {queued.length ? (
                <div className="dash-queue">
                  <span className="dash-label">{t("dash.queued", { count: queued.length })}</span>
                  <ul>
                    {queued.slice(0, 4).map((run, index) => (
                      <li key={run.run_id}>
                        <Link href={`/runs/${run.run_id}`}>{run.title ?? run.case_id ?? run.run_id}</Link>
                        <span className="small muted">{index === 0 ? t("dash.next") : `#${index + 1}`}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
              <Link href="/runs?status=active" className="dash-more small">
                {t("dash.allActive")}
              </Link>
            </section>
          </div>

          <section className="panel dash-recent" aria-labelledby="dash-recent-title">
            <div className="dash-section-head">
              <h2 id="dash-recent-title">{t("dash.recent")}</h2>
              <Link href="/runs" className="small">
                {t("dash.allRuns")}
              </Link>
            </div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">{t("dash.col.status")}</th>
                    <th scope="col">{t("dash.col.case")}</th>
                    <th scope="col">{t("dash.col.mode")}</th>
                    <th scope="col">{t("dash.col.environment")}</th>
                    <th scope="col" className="num">
                      {t("dash.col.duration")}
                    </th>
                    <th scope="col" className="num">
                      {t("dash.col.started")}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {latest.map((run) => (
                    <tr key={run.run_id} className="row-clickable" onClick={(event) => {
                      if (!(event.target as HTMLElement).closest("a,button")) navigate(`/runs/${run.run_id}`);
                    }}>
                      <td>
                        <StatusChip status={run.status} />
                      </td>
                      <td>
                        <Link href={`/runs/${run.run_id}`} className="run-title">
                          {run.title ?? run.case_id ?? run.run_id}
                        </Link>
                      </td>
                      <td>
                        <span className={`tag tag-${runMode(run)}`}>{runMode(run)}</span>
                      </td>
                      <td className="mono small">{run.environment ?? run.settings?.environment ?? <span className="muted">–</span>}</td>
                      <td className="num">{formatDuration(runSeconds(run))}</td>
                      <td className="num nowrap muted">{relativeTime(run.started_at ?? run.created_at, Date.now(), i18n)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      <section className="dash-setups" aria-label={t("dash.setup")}>
        <SetupCard href="/cases" icon="cases" label={t("nav.cases")} value={cases.data ? tn("dash.cases", caseList.length) : "–"} detail={cases.data ? `${tn("dash.drafts", drafts)} · ${tn("dash.folders", cases.data.folders?.length ?? 0)}` : ""} />
        <SetupCard href="/environments" icon="envs" label={t("nav.environments")} value={envs.data ? tn("dash.envs", envList.length) : "–"} detail={envs.data ? t("dash.envKinds", { web: envList.length - native, native }) : ""} />
        <SetupCard
          href="/models"
          icon="models"
          label={t("dash.setup.model")}
          value={models.data ? (models.data.model === "auto" ? models.data.provider : models.data.model) : "–"}
          detail={models.data ? `${models.data.model === "auto" ? t("dash.modelAuto") : ""}${hybrid?.available ? t("dash.hybridReady") : models.data.modes.pure.available ? t("dash.pureOnly") : t("dash.notReady")}` : ""}
        />
        <SetupCard
          href="/integrations"
          icon="cloud"
          label={t("nav.integrations")}
          value={clouds.data ? (connected.length ? tn("dash.clouds", connected.length) : t("dash.noCloud")) : "–"}
          detail={clouds.data ? (connected.length ? connected.map((cloud) => cloud.name).join(" · ") : t("dash.connectCloud")) : ""}
        />
      </section>

      {starting ? (
        <StartRunDialog
          onClose={() => setStarting(false)}
          onStarted={(runId, batch) => {
            setStarting(false);
            void client.invalidateQueries({ queryKey: ["runs"] });
            void client.invalidateQueries({ queryKey: ["dashboard"] });
            navigate(batch ? `/runs?batch=${encodeURIComponent(batch)}` : `/runs/${runId}`);
          }}
        />
      ) : null}
    </section>
  );
}
