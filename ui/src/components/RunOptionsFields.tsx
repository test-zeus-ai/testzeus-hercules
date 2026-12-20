import { useState, type ReactNode } from "react";
import { DEFAULT_APPROVAL_TIMEOUT_S, MAX_APPROVAL_TIMEOUT_S, MAX_TERM_LENGTH, MAX_TERMS, type OptionErrors, type RunOptions } from "../lib/runOptions";
import type { Impact } from "../lib/types";
import { useI18n, type MessageKey, type Translator } from "../lib/i18n";
import { Field } from "./Field";

const FAIL_ON: Array<[Impact | "", MessageKey]> = [
  ["", "opt.failOn.report"],
  ["critical", "opt.failOn.critical"],
  ["serious", "opt.failOn.serious"],
  ["moderate", "opt.failOn.moderate"],
  ["minor", "opt.failOn.minor"],
];

function CheckOption({ id, label, help, checked, onChange }: { id: string; label: string; help: ReactNode; checked: boolean; onChange: (checked: boolean) => void }) {
  return (
    <div className="check-option">
      <input id={id} type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} aria-describedby={`${id}-help`} />
      <label htmlFor={id}>{label}</label>
      <span className="field-help" id={`${id}-help`}>
        {help}
      </span>
    </div>
  );
}

/** The "Quality checks" and "Human in the loop" groups of the start-run dialog. */
export function RunOptionsFields({ value, errors, onChange }: { value: RunOptions; errors: OptionErrors; onChange: (next: RunOptions) => void }) {
  const { t } = useI18n();
  const set = <K extends keyof RunOptions>(key: K, next: RunOptions[K]) => onChange({ ...value, [key]: next });
  const checking = value.a11y || value.visual;
  const asking = value.confirmDestructive || value.askOnFailure;
  return (
    <>
      <OptionGroup title={t("opt.quality")} summary={qualitySummary(value, t)}>
        <div className="check-options">
          <CheckOption id="start-a11y" label={t("opt.a11y")} help={t("opt.a11yHelp")} checked={value.a11y} onChange={(checked) => set("a11y", checked)} />
          <CheckOption id="start-visual" label={t("opt.visual")} help={t("opt.visualHelp")} checked={value.visual} onChange={(checked) => set("visual", checked)} />
        </div>
        <Field id="start-fail-on" label={t("opt.failOn")} help={checking ? t("opt.failOnHelp") : t("opt.failOnOff")}>
          <select value={value.failOn} onChange={(event) => set("failOn", event.target.value as Impact | "")} disabled={!checking}>
            {FAIL_ON.map(([id, label]) => (
              <option key={id || "report"} value={id}>
                {t(label)}
              </option>
            ))}
          </select>
        </Field>
      </OptionGroup>

      <OptionGroup title={t("opt.plan")} summary={planSummary(value, t)}>
        <Field id="start-plan-review" label={t("opt.planReview")} help={t("opt.planReviewHelp")}>
          <select value={value.planReview} onChange={(event) => set("planReview", event.target.value as RunOptions["planReview"])}>
            <option value="">{t("opt.plan.default")}</option>
            <option value="auto">{t("opt.plan.auto")}</option>
            <option value="ask">{t("opt.plan.ask")}</option>
          </select>
        </Field>
        <div className="check-options">
          <CheckOption
            id="start-strict"
            label={t("opt.strict")}
            help={t("opt.strictHelp")}
            checked={value.strict}
            onChange={(checked) => set("strict", checked)}
          />
        </div>
      </OptionGroup>

      <OptionGroup title={t("opt.hitl")} summary={askingSummary(value, t)}>
        <div className="check-options">
          <CheckOption
            id="start-confirm-destructive"
            label={t("opt.confirm")}
            help={t("opt.confirmHelp")}
            checked={value.confirmDestructive}
            onChange={(checked) => set("confirmDestructive", checked)}
          />
          <CheckOption id="start-ask-on-failure" label={t("opt.askFail")} help={t("opt.askFailHelp")} checked={value.askOnFailure} onChange={(checked) => set("askOnFailure", checked)} />
        </div>
        <div className="field-row">
          <Field
            id="start-destructive-terms"
            label={t("opt.terms")}
            error={errors.destructiveTerms ?? undefined}
            help={value.confirmDestructive ? t("opt.termsHelp", { max: MAX_TERMS, length: MAX_TERM_LENGTH }) : t("opt.termsOff")}
          >
            <input type="text" value={value.destructiveTerms} onChange={(event) => set("destructiveTerms", event.target.value)} placeholder={t("opt.termsPlaceholder")} disabled={!value.confirmDestructive} autoComplete="off" spellCheck={false} />
          </Field>
          <Field
            id="start-approval-timeout"
            label={t("opt.timeout")}
            error={errors.approvalTimeout ?? undefined}
            help={asking ? t("opt.timeoutHelp") : t("opt.timeoutOff")}
          >
            <input type="number" inputMode="numeric" min={1} max={MAX_APPROVAL_TIMEOUT_S} step="any" value={value.approvalTimeout} onChange={(event) => set("approvalTimeout", event.target.value)} placeholder={String(DEFAULT_APPROVAL_TIMEOUT_S)} disabled={!asking} />
          </Field>
        </div>
      </OptionGroup>
    </>
  );
}

/** A collapsible group of options: closed unless it already holds a choice, with what is set beside its title. */
export function OptionGroup({ title, summary, children }: { title: string; summary: string | null; children: ReactNode }) {
  const [open, setOpen] = useState(summary !== null);
  return (
    <details className="field option-group option-details" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>
        <span className="option-group-title">{title}</span>
        {!open && summary ? <span className="option-group-summary">{summary}</span> : null}
      </summary>
      <fieldset className="option-group-body">
        <legend className="visually-hidden">{title}</legend>
        {children}
      </fieldset>
    </details>
  );
}

function qualitySummary(value: RunOptions, t: Translator["t"]): string | null {
  const on = [value.a11y ? t("opt.a11y") : "", value.visual ? t("opt.visual") : ""].filter(Boolean);
  if (!on.length) return null;
  return on.join(", ") + (value.failOn ? t("opt.failOnSummary", { impact: value.failOn }) : "");
}

function planSummary(value: RunOptions, t: Translator["t"]): string | null {
  const on = [value.planReview === "ask" ? t("opt.plan.askSummary") : value.planReview === "auto" ? t("opt.plan.autoSummary") : "", value.strict ? t("opt.strictSummary") : ""].filter(Boolean);
  return on.length ? on.join(", ") : null;
}

function askingSummary(value: RunOptions, t: Translator["t"]): string | null {
  const on = [value.confirmDestructive ? t("opt.confirmSummary") : "", value.askOnFailure ? t("opt.askFailSummary") : ""].filter(Boolean);
  return on.length ? on.join(", ") : null;
}
