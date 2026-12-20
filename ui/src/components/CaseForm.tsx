import { Field, RequiredNote } from "./Field";
import { SuggestInput, type Suggestion } from "./PlaceholderSuggest";
import { useI18n } from "../lib/i18n";
import { unquotedPlaceholders, type CaseFormValue, type FormDatum, type FormErrors, type FormStep } from "../lib/caseForm";

/** The structured TestCase form. Pure: the value and errors come from the parent. */
export function CaseForm({
  value,
  errors,
  onChange,
  showTestData = true,
  environments = [],
  suggestions = [],
}: {
  value: CaseFormValue;
  errors: FormErrors;
  onChange: (value: CaseFormValue) => void;
  showTestData?: boolean;
  environments?: string[];
  suggestions?: Suggestion[];
}) {
  const { t } = useI18n();
  const chosenEnvironment = value.environmentRef.trim();
  const set = <K extends keyof CaseFormValue>(key: K, next: CaseFormValue[K]) => onChange({ ...value, [key]: next });
  const setStep = (offset: number, change: Partial<FormStep>) => set("steps", value.steps.map((step, index) => (index === offset ? { ...step, ...change } : step)));
  const moveStep = (offset: number, by: number) => {
    const target = offset + by;
    if (target < 0 || target >= value.steps.length) return;
    const steps = [...value.steps];
    [steps[offset], steps[target]] = [steps[target], steps[offset]];
    set("steps", steps);
  };

  return (
    <div className="case-form">
      <RequiredNote />
      <div className="field-row">
        <Field id="case-id" label={t("cases.form.id")} error={errors.id} help={t("cases.form.idHelp")} required>
          <input className="mono" value={value.id} onChange={(event) => set("id", event.target.value)} />
        </Field>
        <Field id="case-priority" label={t("cases.form.priority")}>
          <select value={value.priority} onChange={(event) => set("priority", event.target.value as CaseFormValue["priority"])}>
            <option value="low">{t("cases.form.priority.low")}</option>
            <option value="medium">{t("cases.form.priority.medium")}</option>
            <option value="high">{t("cases.form.priority.high")}</option>
            <option value="critical">{t("cases.form.priority.critical")}</option>
          </select>
        </Field>
        <Field id="case-status" label={t("cases.form.status")}>
          <select value={value.status} onChange={(event) => set("status", event.target.value as CaseFormValue["status"])}>
            <option value="ready">{t("cases.form.status.ready")}</option>
            <option value="draft">{t("cases.form.status.draft")}</option>
          </select>
        </Field>
      </div>
      <Field id="case-title" label={t("cases.form.title")} error={errors.title} required>
        <input value={value.title} onChange={(event) => set("title", event.target.value)} />
      </Field>
      <div className="field-row">
        <Field id="case-env" label={t("start.environment")} error={errors.environmentRef} help={t("cases.form.envHelp")}>
          <select className="mono" value={chosenEnvironment} onChange={(event) => set("environmentRef", event.target.value)}>
            <option value="">{t("common.none")}</option>
            {environments.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
            {chosenEnvironment && !environments.includes(chosenEnvironment) ? <option value={chosenEnvironment}>{t("cases.form.notSaved", { name: chosenEnvironment })}</option> : null}
          </select>
        </Field>
        <Field id="case-base-url" label={t("start.baseUrl")} error={errors.baseUrl}>
          <input className="mono" value={value.baseUrl} onChange={(event) => set("baseUrl", event.target.value)} placeholder="http://localhost:3000" />
        </Field>
        <Field id="case-viewport" label={t("cases.form.viewport")} error={errors.viewport}>
          <input className="mono" value={value.viewport} onChange={(event) => set("viewport", event.target.value)} placeholder="1280x800" />
        </Field>
      </div>
      <Field id="case-tags" label={t("cases.form.tags")} help={t("cases.form.tagsHelp")}>
        <input value={value.tags} onChange={(event) => set("tags", event.target.value)} />
      </Field>

      <fieldset className="steps-editor">
        <legend className="is-required">{t("cases.form.steps")}</legend>
        {errors.steps ? <p className="field-error" role="alert">{errors.steps}</p> : null}
        <ol>
          {value.steps.map((step, offset) => {
            const actionError = errors[`steps.${offset}.action`];
            const placeholderError = errors[`steps.${offset}.placeholders`];
            const bare = [...unquotedPlaceholders(step.action), ...unquotedPlaceholders(step.expected)];
            return (
              <li key={offset} className="step-row">
                <span className="step-number" aria-hidden="true">
                  {offset + 1}
                </span>
                <div className="step-fields">
                  <label className="visually-hidden" htmlFor={`step-${offset}-action`}>
                    {t("cases.form.stepAction", { step: offset + 1 })}
                  </label>
                  <SuggestInput
                    id={`step-${offset}-action`}
                    suggestions={suggestions}
                    value={step.action}
                    placeholder={t("cases.form.actionPlaceholder")}
                    onChange={(action) => setStep(offset, { action })}
                    aria-invalid={Boolean(actionError)}
                    aria-describedby={actionError ? `step-${offset}-error` : undefined}
                  />
                  <label className="visually-hidden" htmlFor={`step-${offset}-expected`}>
                    {t("cases.form.stepExpected", { step: offset + 1 })}
                  </label>
                  <SuggestInput id={`step-${offset}-expected`} suggestions={suggestions} value={step.expected} placeholder={t("cases.form.expectedPlaceholder")} onChange={(expected) => setStep(offset, { expected })} />
                  {actionError || placeholderError ? (
                    <span className="field-error" id={`step-${offset}-error`} role="alert">
                      {actionError ?? placeholderError}
                    </span>
                  ) : bare.length ? (
                    <span className="field-warn">{t("cases.quoteValues")} {bare.map((token) => `${token} → "${token}"`).join(", ")}</span>
                  ) : null}
                </div>
                <div className="step-tools">
                  <button type="button" className="icon-button" onClick={() => moveStep(offset, -1)} disabled={offset === 0} aria-label={t("cases.form.moveUp", { step: offset + 1 })}>
                    ↑
                  </button>
                  <button type="button" className="icon-button" onClick={() => moveStep(offset, 1)} disabled={offset === value.steps.length - 1} aria-label={t("cases.form.moveDown", { step: offset + 1 })}>
                    ↓
                  </button>
                  <button type="button" className="icon-button" onClick={() => set("steps", value.steps.filter((_, index) => index !== offset))} disabled={value.steps.length === 1} aria-label={t("cases.form.remove", { step: offset + 1 })}>
                    ×
                  </button>
                </div>
              </li>
            );
          })}
        </ol>
        <button type="button" className="button button-small" onClick={() => set("steps", [...value.steps, { action: "", expected: "" }])}>
          {t("cases.form.addStep")}
        </button>
      </fieldset>

      {showTestData ? <TestDataEditor rows={value.testData} errors={errors} onChange={(rows) => set("testData", rows)} /> : null}
    </div>
  );
}

export function TestDataEditor({ rows, errors, onChange }: { rows: FormDatum[]; errors: FormErrors; onChange: (rows: FormDatum[]) => void }) {
  const { t } = useI18n();
  const setDatum = (offset: number, change: Partial<FormDatum>) => onChange(rows.map((datum, index) => (index === offset ? { ...datum, ...change } : datum)));
  return (
    <fieldset className="data-editor">
      <legend>{t("cases.data.legend")}</legend>
      <p className="field-help">{t("cases.data.help")}</p>
      {rows.map((datum, offset) => {
        const keyError = errors[`testData.${offset}.key`];
        const valueError = errors[`testData.${offset}.value`];
        return (
          <div key={offset} className="data-row">
            <label className="visually-hidden" htmlFor={`data-${offset}-key`}>
              {t("cases.data.name")}
            </label>
            <input id={`data-${offset}-key`} className="mono" value={datum.key} placeholder={t("cases.data.namePlaceholder")} onChange={(event) => setDatum(offset, { key: event.target.value })} aria-invalid={Boolean(keyError)} />
            <label className="visually-hidden" htmlFor={`data-${offset}-value`}>
              {datum.secret ? t("cases.data.envVar") : t("cases.data.value")}
            </label>
            <input
              id={`data-${offset}-value`}
              className={datum.secret ? "mono" : undefined}
              value={datum.value}
              placeholder={datum.secret ? "ENV_VAR_NAME" : t("cases.data.valuePlaceholder")}
              onChange={(event) => setDatum(offset, { value: event.target.value })}
              aria-invalid={Boolean(valueError)}
            />
            <label className="field-check">
              <input type="checkbox" checked={datum.secret} onChange={(event) => setDatum(offset, { secret: event.target.checked })} /> {t("cases.data.secret")}
            </label>
            <button type="button" className="icon-button" onClick={() => onChange(rows.filter((_, index) => index !== offset))} aria-label={t("cases.data.remove", { name: datum.key || t("cases.data.row") })}>
              ×
            </button>
            {keyError || valueError ? (
              <span className="field-error data-error" role="alert">
                {keyError ?? valueError}
              </span>
            ) : null}
          </div>
        );
      })}
      <button type="button" className="button button-small" onClick={() => onChange([...rows, { key: "", value: "", secret: false }])}>
        {t("cases.data.add")}
      </button>
    </fieldset>
  );
}
