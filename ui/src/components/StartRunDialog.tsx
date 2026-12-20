import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent, type SelectHTMLAttributes } from "react";
import { api, post } from "../lib/api";
import { isCaseList, isModelsReport, isRunCase } from "../lib/guards";
import { BASE_URL_PATTERN, environmentTag } from "../lib/caseForm";
import { targetSummary } from "../lib/environmentForm";
import { formFromSettings, rerunOptionsBody, runOptionsBody, validateRunOptions, type RunOptions } from "../lib/runOptions";
import { folderOptions, within } from "../lib/caseTree";
import type { CaseListing, Environment, ModelsReport, RerunScope, RunView, TestCase } from "../lib/types";
import { useI18n, rich } from "../lib/i18n";
import { AnimatedHeight } from "./AnimatedHeight";
import { Field } from "./Field";
import { Icon } from "./Icon";
import { Modal } from "./Modal";
import { OptionGroup, RunOptionsFields } from "./RunOptionsFields";
import { TargetIcon } from "./TargetIcon";

type Source = "saved" | "folder" | "description";

export interface StartRunInitial {
  source?: Source;
  casePath?: string;
  folder?: string;
  /** A feature from the case editor, unsaved changes included: the dialog runs it as it is, with no source to pick. */
  editor?: { name: string | null; gherkin: string; testData?: Record<string, string | { secret: string }> };
}

/** Re-run this finished run instead of starting a new case: the fields start from its options. */
export interface RerunOf {
  run: RunView;
  scope: RerunScope;
}

interface BatchCreated {
  batch: string;
  folder: string;
  runs: { run_id: string }[];
  skipped: { name: string; reason: string }[];
}

/**
 * A select whose field shows the chosen environment's name followed by its target icon (a browser or a
 * native app); "None" shows as a plain select. The name and icon are drawn over the select, whose own
 * text is hidden, so clicks, keys and the option list stay the select's.
 */
function EnvironmentSelect({ selected, ...select }: { selected?: Environment } & SelectHTMLAttributes<HTMLSelectElement>) {
  const { t } = useI18n();
  const name = selected?.name ?? (select.value ? t("start.notSaved", { name: String(select.value) }) : "");
  return (
    <span className={`select-with-icon${name ? " has-display" : ""}`}>
      <select {...select} />
      {name ? (
        <span className="select-display" aria-hidden="true">
          <span className="select-display-text">{name}</span>
          {selected ? (
            <TargetIcon env={selected} />
          ) : (
            <span className="env-target">
              <Icon name="envs" size={16} />
            </span>
          )}
        </span>
      ) : null}
    </span>
  );
}

export function StartRunDialog({ onClose, onStarted, initial = {}, rerun }: { onClose: () => void; onStarted: (runId: string, batch?: string) => void; initial?: StartRunInitial; rerun?: RerunOf }) {
  const i18n = useI18n();
  const { t, tn } = i18n;
  const cases = useQuery({ queryKey: ["cases"], queryFn: () => api<CaseListing>("/api/cases", { guard: isCaseList }), enabled: !rerun });
  const envs = useQuery({ queryKey: ["environments"], queryFn: () => api<{ environments: Environment[] }>("/api/environments") });
  const models = useQuery({ queryKey: ["models", false], queryFn: () => api<ModelsReport>("/api/models", { guard: isModelsReport }) });
  const [source, setSource] = useState<Source>(initial.source ?? "saved");
  const [casePath, setCasePath] = useState(initial.casePath ?? "");
  const [folder, setFolder] = useState(initial.folder ?? "");
  const [subfolders, setSubfolders] = useState(true);
  const [description, setDescription] = useState("");
  const [initialForm] = useState(() => formFromSettings(rerun?.run.settings));
  const [chosenEnvironment, setChosenEnvironment] = useState<string | null>(initialForm.environment || null);
  const [baseUrl, setBaseUrl] = useState(initialForm.baseUrl);
  const [mode, setMode] = useState(initialForm.mode);
  const [egress, setEgress] = useState(initialForm.egress);
  const [headed, setHeaded] = useState(initialForm.headed);
  const [options, setOptions] = useState<RunOptions>(initialForm.options);
  const [localError, setLocalError] = useState<string | null>(null);

  const validCases = (cases.data?.cases ?? []).filter((entry) => entry.valid);
  const chosenCase = casePath || validCases[0]?.path || "";
  const folderCases = (cases.data?.cases ?? []).filter((entry) => (subfolders ? within(entry.folder ?? "", folder) : (entry.folder ?? "") === folder));
  const folderReady = folderCases.filter((entry) => entry.valid && entry.status !== "draft").length;
  const folderSkipped = folderCases.length - folderReady;
  const rerunCase = useQuery({
    queryKey: ["run-case", rerun?.run.run_id],
    queryFn: () => api<{ test_case: TestCase }>(`/api/runs/${encodeURIComponent(rerun?.run.run_id ?? "")}/case`, { guard: isRunCase }),
    enabled: Boolean(rerun),
    staleTime: Infinity,
  });
  const editor = rerun ? undefined : initial.editor;
  const caseEnvironment = rerun
    ? (rerunCase.data?.test_case.environment?.ref ?? null)
    : editor
      ? environmentTag(editor.gherkin)
      : source === "saved"
        ? (validCases.find((entry) => entry.path === chosenCase)?.environment ?? null)
        : null;
  const environment = chosenEnvironment ?? caseEnvironment ?? "";
  const requestedEnvironment = environment !== caseEnvironment ? environment : rerun ? initialForm.environment : "";
  const start = useMutation({
    mutationFn: (body: Record<string, unknown>) => post<{ run_id: string }>(rerun ? `/api/runs/${encodeURIComponent(rerun.run.run_id)}/rerun` : "/api/runs", body),
    onSuccess: (created) => onStarted(created.run_id),
  });
  const startBatch = useMutation({
    mutationFn: (body: Record<string, unknown>) => post<BatchCreated>("/api/runs/batch", body),
    onSuccess: (created) => {
      if (created.runs.length) onStarted(created.runs[0].run_id, created.batch);
      else setLocalError(t("start.err.nothingRan", { reasons: created.skipped.map((skip) => `${skip.name} (${skip.reason})`).join("; ") }));
    },
  });

  const optionErrors = validateRunOptions(options);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setLocalError(null);
    const invalid = optionErrors.destructiveTerms ? "start-destructive-terms" : optionErrors.approvalTimeout ? "start-approval-timeout" : null;
    if (invalid) {
      document.getElementById(invalid)?.focus();
      return;
    }
    if (baseUrl.trim() && !BASE_URL_PATTERN.test(baseUrl.trim())) return setLocalError(t("start.err.baseUrl"));
    if (rerun) {
      start.mutate({ scope: rerun.scope, ...rerunOptionsBody({ environment: requestedEnvironment, baseUrl, mode, egress, headed, options }) });
      return;
    }
    const body: Record<string, unknown> = { mode };
    if (!editor && source === "folder") {
      if (!folderReady) return setLocalError(folderCases.length ? t("start.err.folderDrafts") : t("start.err.folderEmpty"));
      if (baseUrl.trim()) body.base_url = baseUrl.trim();
      if (requestedEnvironment) body.environment = requestedEnvironment;
      if (egress) body.egress = egress;
      if (headed) body.headed = true;
      startBatch.mutate({ ...body, folder, subfolders, ...runOptionsBody(options) });
      return;
    }
    if (editor) {
      body.gherkin = editor.gherkin;
      if (editor.testData && Object.keys(editor.testData).length) body.test_data = editor.testData;
    } else if (source === "saved") {
      if (!chosenCase) return setLocalError(t("start.err.pickCase"));
      body.case_path = chosenCase;
    } else {
      if (!description.trim()) return setLocalError(t("start.err.describe"));
      body.description = description;
    }
    if (baseUrl.trim()) body.base_url = baseUrl.trim();
    if (requestedEnvironment) body.environment = requestedEnvironment;
    if (egress) body.egress = egress;
    if (headed) body.headed = true;
    start.mutate({ ...body, ...runOptionsBody(options) });
  };

  const hybrid = models.data?.modes.hybrid;
  const error = localError ?? (start.error as Error | null)?.message ?? (startBatch.error as Error | null)?.message ?? null;
  const savedEnvs = envs.data?.environments ?? [];
  const selectedEnv = savedEnvs.find((env) => env.name === environment);

  return (
    <Modal title={rerun ? (rerun.scope === "failed_only" ? t("start.rerunFailedTitle") : t("start.rerunTitle")) : t("start.title")} onClose={onClose} wide>
      <form className="form" onSubmit={submit} noValidate>
        {rerun ? (
          <div className="field rerun-of">
            <span className="field-label">{t("start.what")}</span>
            <p>
              {rich(t(rerun.scope === "failed_only" ? "start.rerunWhatFailed" : "start.rerunWhat"), {
                title: <strong>{rerun.run.title ?? rerun.run.case_id ?? rerun.run.run_id}</strong>,
                id: <span className="mono">{rerun.run.run_id}</span>,
              })}
            </p>
          </div>
        ) : editor ? (
          <div className="field rerun-of">
            <span className="field-label">{t("start.what")}</span>
            <p>
              {rich(t("start.editorWhat"), { name: <strong>{editor.name ?? t("start.newCase")}</strong> })}
            </p>
          </div>
        ) : (
          <>
            <fieldset className="field">
              <legend>{t("start.what")}</legend>
              <div className="segmented" role="radiogroup" aria-label={t("start.source")}>
                {(
                  [
                    ["saved", t("start.source.saved")],
                    ["folder", t("start.source.folder")],
                    ["description", t("start.source.description")],
                  ] as const
                ).map(([id, label]) => (
                  <label key={id} className={`segment${source === id ? " segment-on" : ""}`}>
                    <input
                      type="radio"
                      name="source"
                      value={id}
                      checked={source === id}
                      onChange={() => {
                        setSource(id);
                        setChosenEnvironment(null);
                      }}
                      className="visually-hidden"
                    />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>

            <AnimatedHeight swapKey={source}>
              {source === "saved" ? (
                <Field id="start-case" label={t("start.case")} required>
                  <select
                    value={chosenCase}
                    onChange={(event) => {
                      setCasePath(event.target.value);
                      setChosenEnvironment(null);
                    }}
                    disabled={validCases.length === 0}
                  >
                    {validCases.length === 0 ? <option value="">{t("start.noCases")}</option> : null}
                    {validCases.map((entry) => (
                      <option key={entry.path} value={entry.path} title={entry.name}>
                        {entry.title ?? entry.name}
                      </option>
                    ))}
                  </select>
                </Field>
              ) : source === "folder" ? (
                <div className="field-row">
                  <Field
                    id="start-folder"
                    label={t("start.folder")}
                    required
                    help={`${tn("start.folderRuns", folderReady)}${folderSkipped ? tn("start.folderSkipped", folderSkipped) : ""}${t("start.period")}`}
                  >
                    <select value={folder} onChange={(event) => setFolder(event.target.value)}>
                      <option value="">{t("start.allCases")}</option>
                      {folderOptions(cases.data?.folders ?? []).map((option) => (
                        <option key={option.path} value={option.path}>
                          {option.path}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <label className="field field-check field-check-inline">
                    <input type="checkbox" checked={subfolders} onChange={(event) => setSubfolders(event.target.checked)} />
                    <span>{t("start.subfolders")}</span>
                  </label>
                </div>
              ) : (
                <Field id="start-description" label={t("start.steps")} required help={t("start.stepsHelp")}>
                  <textarea rows={6} value={description} onChange={(event) => setDescription(event.target.value)} placeholder={t("start.stepsPlaceholder")} />
                </Field>
              )}
            </AnimatedHeight>
          </>
        )}

        <div className="field-row">
          <Field
            id="start-environment"
            label={t("start.environment")}
            help={
              !rerun && source === "folder"
                ? t("start.envFolderHelp")
                : caseEnvironment
                  ? t("start.envCaseHelp", { env: caseEnvironment })
                  : undefined
            }
          >
            <EnvironmentSelect selected={selectedEnv} value={environment} onChange={(event) => setChosenEnvironment(event.target.value)}>
              <option value="" disabled={Boolean(caseEnvironment)}>
                {!rerun && source === "folder" ? t("start.envOwn") : t("common.none")}
              </option>
              {environment && envs.data && !selectedEnv ? <option value={environment}>{t("start.notSaved", { name: environment })}</option> : null}
              {savedEnvs.map((env) => (
                <option key={env.name} value={env.name} title={targetSummary(env, i18n)}>
                  {env.name}
                </option>
              ))}
            </EnvironmentSelect>
          </Field>
          <Field id="start-base-url" label={t("start.baseUrl")}>
            <input type="url" inputMode="url" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} placeholder={t("start.baseUrlPlaceholder")} />
          </Field>
        </div>

        <div className="field-row">
          <Field id="start-mode" label={t("start.mode")}>
            <select value={mode} onChange={(event) => setMode(event.target.value)}>
              <option value="auto">{t("start.mode.auto")}</option>
              <option value="pure">{t("start.mode.pure")}</option>
              <option value="hybrid" disabled={hybrid ? !hybrid.key_set : false}>
                {t("start.mode.hybrid")}
                {hybrid && !hybrid.key_set ? t("start.mode.noKey") : ""}
              </option>
            </select>
          </Field>
          <Field id="start-egress" label={t("start.egress")}>
            <select value={egress} onChange={(event) => setEgress(event.target.value)}>
              <option value="">{t("start.egress.default", { policy: models.data?.egress_policy ?? "local" })}</option>
              <option value="local">{t("start.egress.local")}</option>
              <option value="hybrid-text">{t("start.egress.hybridText")}</option>
              <option value="hybrid">{t("start.egress.hybrid")}</option>
            </select>
          </Field>
        </div>

        <RunOptionsFields value={options} errors={optionErrors} onChange={setOptions} />

        <OptionGroup title={t("start.advanced")} summary={headed ? t("start.headedSummary") : null}>
          <label className="field field-check">
            <input type="checkbox" checked={headed} onChange={(event) => setHeaded(event.target.checked)} />
            <span>{t("start.headed")}</span>
          </label>
        </OptionGroup>

        {error ? (
          <p className="callout callout-fail" role="alert">
            {error}
          </p>
        ) : null}
        <footer className="form-actions">
          <button type="button" className="button button-ghost" onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="submit" className="button button-primary" disabled={start.isPending || startBatch.isPending}>
            {start.isPending || startBatch.isPending ? t("start.starting") : rerun ? t("start.startRerun") : source === "folder" ? tn("start.runFolder", folderReady) : t("start.startRun")}
          </button>
        </footer>
      </form>
    </Modal>
  );
}
