import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useLocation, useSearch } from "wouter";
import { Bugsy } from "../components/Brand";
import { Icon } from "../components/Icon";
import { StartRunDialog, type RerunOf } from "../components/StartRunDialog";
import { StatusChip } from "../components/StatusChip";
import { api, remove } from "../lib/api";
import { isRunList } from "../lib/guards";
import { stepLabel } from "../lib/timeline";
import { agentName, failingStep, formatCost, formatDateTime, formatDuration, localZoneName, runMode, runSeconds } from "../lib/format";
import { FINAL_STATUSES, type RunView } from "../lib/types";
import { useI18n, type MessageKey } from "../lib/i18n";

const FILTERS = [
  { id: "all", label: "runs.filter.all" },
  { id: "active", label: "runs.filter.active" },
  { id: "failed", label: "runs.filter.failed" },
  { id: "passed", label: "runs.filter.passed" },
  { id: "error", label: "runs.filter.error" },
  { id: "cancelled", label: "runs.filter.cancelled" },
] as const satisfies ReadonlyArray<{ id: string; label: MessageKey }>;
type FilterId = (typeof FILTERS)[number]["id"];

/** Newest runs the list shows; older ones stay in .hercules/runs and open by their URL. */
export const RUN_LIMIT = 200;
/** Poll fast only while a run is queued or running; a finished list changes only when a run starts. */
export const ACTIVE_POLL_MS = 1500;
export const IDLE_POLL_MS = 10_000;

export function runsPollInterval(runs: readonly RunView[] | undefined): number {
  return runs?.some((run) => !FINAL_STATUSES.has(run.status)) ? ACTIVE_POLL_MS : IDLE_POLL_MS;
}

function matchesFilter(run: RunView, filter: FilterId): boolean {
  if (filter === "all") return true;
  if (filter === "active") return !FINAL_STATUSES.has(run.status);
  return run.status === filter;
}

function useFilters() {
  const search = useSearch();
  const [location, navigate] = useLocation();
  const params = new URLSearchParams(search);
  const status = (FILTERS.some((item) => item.id === params.get("status")) ? params.get("status") : "all") as FilterId;
  const query = params.get("q") ?? "";
  const mode = params.get("mode") ?? "any";
  const batch = params.get("batch") ?? "";
  const set = (key: string, value: string, fallback: string) => {
    const next = new URLSearchParams(search);
    if (value === fallback) next.delete(key);
    else next.set(key, value);
    const text = next.toString();
    navigate(`${location}${text ? `?${text}` : ""}`, { replace: true });
  };
  return { status, query, mode, batch, clearBatch: () => set("batch", "", ""), setStatus: (value: FilterId) => set("status", value, "all"), setQuery: (value: string) => set("q", value, ""), setMode: (value: string) => set("mode", value, "any") };
}

export function RunsScreen() {
  const { t, tn, locale } = useI18n();
  const [, navigate] = useLocation();
  const client = useQueryClient();
  const filters = useFilters();
  const [starting, setStarting] = useState(false);
  const [rerunOf, setRerunOf] = useState<RerunOf | null>(null);
  // Bumped by each filter switch: the list remounts and its rows fade in one after another (not on first load).
  const [switches, setSwitches] = useState(0);
  const runs = useQuery({
    queryKey: ["runs", filters.batch],
    queryFn: () => api<{ runs: RunView[] }>(`/api/runs?limit=${RUN_LIMIT}&with_result=true${filters.batch ? `&batch=${encodeURIComponent(filters.batch)}` : ""}`, { guard: isRunList }),
    refetchInterval: (query) => runsPollInterval(query.state.data?.runs),
  });

  const drop = useMutation({
    mutationFn: (runId: string) => remove<{ run_id: string; removed: boolean }>(`/api/runs/${encodeURIComponent(runId)}`),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["runs"] }),
  });

  const all = useMemo(() => runs.data?.runs ?? [], [runs.data]);
  const batchFolder = filters.batch ? (all.find((run) => run.folder !== undefined && run.folder !== null)?.folder ?? null) : null;
  const visible = useMemo(() => {
    const needle = filters.query.trim().toLowerCase();
    return all.filter((run) => {
      if (!matchesFilter(run, filters.status)) return false;
      if (filters.mode !== "any" && runMode(run) !== filters.mode) return false;
      if (!needle) return true;
      return [run.run_id, run.case_id ?? "", run.title ?? ""].some((text) => text.toLowerCase().includes(needle));
    });
  }, [all, filters.status, filters.mode, filters.query]);
  const counts = useMemo(() => Object.fromEntries(FILTERS.map((item) => [item.id, all.filter((run) => matchesFilter(run, item.id)).length])), [all]);

  return (
    <section className="page" aria-labelledby="runs-title">
      <header className="page-head">
        <div>
          <h1 id="runs-title">{t("nav.runs")}</h1>
          <p className="page-sub">{t("runs.sub")}</p>
        </div>
        <button type="button" className="button button-primary" onClick={() => setStarting(true)}>
          <Icon name="play" size={14} /> {t("dash.start")}
        </button>
      </header>

      <div className="toolbar" role="search">
        <div className="segmented" role="group" aria-label={t("runs.filterStatus")}>
          {FILTERS.map((item) => (
            <button key={item.id} type="button" className={`segment${filters.status === item.id ? " segment-on" : ""}`} aria-pressed={filters.status === item.id} onClick={() => {
                if (item.id === filters.status) return;
                filters.setStatus(item.id);
                setSwitches((count) => count + 1);
              }}>
              {t(item.label)}
              <span className="segment-count">{counts[item.id] ?? 0}</span>
            </button>
          ))}
        </div>
        <div className="field-inline">
          <select aria-label={t("runs.filterMode")} value={filters.mode} onChange={(event) => filters.setMode(event.target.value)}>
            <option value="any">{t("runs.mode.any")}</option>
            <option value="pure">{t("runs.mode.pure")}</option>
            <option value="hybrid">{t("runs.mode.hybrid")}</option>
            <option value="test">{t("runs.mode.test")}</option>
          </select>
        </div>
        <label className="search">
          <Icon name="search" size={14} />
          <span className="visually-hidden">{t("runs.search")}</span>
          <input type="search" placeholder={t("runs.searchPlaceholder")} value={filters.query} onChange={(event) => filters.setQuery(event.target.value)} />
        </label>
      </div>

      {filters.batch ? (
        <p className="callout callout-note batch-note" role="note">
          <span>
            {tn("runs.batch", all.length)}
            {batchFolder !== null ? (
              <>
                {t("runs.batchOf")} <strong>{batchFolder || t("runs.allCases")}</strong>
              </>
            ) : null}
            {t("start.period")}
          </span>
          <button type="button" className="link-button" onClick={filters.clearBatch}>
            {t("runs.showAll")}
          </button>
        </p>
      ) : null}

      {all.length >= RUN_LIMIT ? (
        <p className="callout callout-note" role="note">
          {t("runs.limitBefore", { limit: RUN_LIMIT })} <code>.hercules/runs</code> {t("runs.limitMiddle")} <code>/runs/&lt;run id&gt;</code>{t("start.period")}
        </p>
      ) : null}

      {runs.isError ? <p className="callout callout-fail">{t("runs.loadError", { message: (runs.error as Error).message })}</p> : null}
      {drop.error ? (
        <p className="callout callout-fail" role="alert">
          {(drop.error as Error).message}
        </p>
      ) : null}
      {runs.isPending ? <p className="muted">{t("runs.loading")}</p> : null}

      {runs.data && visible.length === 0 ? (
        <div key={switches} className={`empty${switches ? " stagger-in" : ""}`}>
          {all.length === 0 ? (
            <div className="empty-hero">
              <Bugsy />
              <p className="empty-title">{t("runs.emptyTitle")}</p>
              <p>{t("runs.emptyBody")}</p>
              <button type="button" className="button" onClick={() => setStarting(true)}>
                {t("runs.startFirst")}
              </button>
            </div>
          ) : (
            <p>{t("runs.noMatch")}</p>
          )}
        </div>
      ) : null}

      {visible.length > 0 ? (
        <div className="table-wrap">
          <table className="table runs-table">
            <thead>
              <tr>
                <th scope="col">{t("dash.col.status")}</th>
                <th scope="col">{t("dash.col.case")}</th>
                <th scope="col">{t("dash.col.mode")}</th>
                <th scope="col">{t("runs.col.started", { zone: localZoneName(new Date(), locale) })}</th>
                <th scope="col" className="num">
                  {t("dash.col.duration")}
                </th>
                <th scope="col" className="num">
                  {t("runs.col.cost")}
                </th>
                <th scope="col">{t("runs.col.failing")}</th>
                <th scope="col">
                  <span className="visually-hidden">{t("runs.col.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody key={switches} className={switches ? "stagger-in" : undefined}>
              {visible.map((run) => {
                const failed = failingStep(run);
                const final = FINAL_STATUSES.has(run.status);
                return (
                  <tr key={run.run_id} className={`row-${run.status}`} onClick={(event) => {
                    if ((event.target as HTMLElement).closest("a,button")) return;
                    navigate(`/runs/${run.run_id}`);
                  }}>
                    <td>
                      <StatusChip status={run.status} />
                    </td>
                    <td className="cell-case">
                      <Link href={`/runs/${run.run_id}`} className="run-title">
                        {run.title ?? run.case_id ?? run.run_id}
                      </Link>
                      <span className="run-meta mono">
                        {run.run_id}
                        {run.parent_run_id ? t("runs.rerunTag") : ""}
                        {run.started_by === "agent" ? t("runs.via", { agent: agentName(run.agent, t("notify.agent")) }) : ""}
                      </span>
                      {run.status === "running" && run.current_step ? (
                        <span className="run-progress">
                          {t("runs.progress", { step: run.current_step, total: run.total_steps ?? "?", action: run.current_action ?? "" })}
                        </span>
                      ) : null}
                    </td>
                    <td>
                      <span className={`tag tag-${runMode(run)}`}>{runMode(run)}</span>
                    </td>
                    <td className="nowrap">{formatDateTime(run.started_at ?? run.created_at, locale)}</td>
                    <td className="num">{formatDuration(runSeconds(run))}</td>
                    <td className="num">{formatCost(run.result?.cost.usd)}</td>
                    <td className="cell-failing">
                      {failed ? (
                        <span title={failed.actual ?? undefined}>
                          <span className="mono">#{failed.index}</span> {stepLabel(failed)}
                        </span>
                      ) : run.reason && run.status !== "passed" ? (
                        <span className="muted" title={run.reason}>
                          {run.reason}
                        </span>
                      ) : (
                        <span className="muted">–</span>
                      )}
                    </td>
                    <td className="cell-actions">
                      <button type="button" className="button button-small" disabled={!final} onClick={() => setRerunOf({ run, scope: "whole" })} title={t("runs.rerunTitle")}>
                        <Icon name="rerun" size={13} /> {t("runs.rerun")}
                      </button>
                      <button
                        type="button"
                        className="button button-small button-ghost button-danger-text"
                        disabled={!final || drop.isPending}
                        onClick={() => {
                          if (window.confirm(t("runs.deletePrompt", { id: run.run_id }))) drop.mutate(run.run_id);
                        }}
                        aria-label={t("runs.deleteLabel", { id: run.run_id })}
                        title={final ? t("runs.deleteTitle") : t("runs.deleteBlocked")}
                      >
                        {t("runs.delete")}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
      {starting || rerunOf ? (
        <StartRunDialog
          key={rerunOf ? `${rerunOf.run.run_id}-${rerunOf.scope}` : "new"}
          rerun={rerunOf ?? undefined}
          onClose={() => {
            setStarting(false);
            setRerunOf(null);
          }}
          onStarted={(runId, batch) => {
            setStarting(false);
            setRerunOf(null);
            void client.invalidateQueries({ queryKey: ["runs"] });
            navigate(batch ? `/runs?batch=${encodeURIComponent(batch)}` : `/runs/${runId}`);
          }}
        />
      ) : null}
    </section>
  );
}
