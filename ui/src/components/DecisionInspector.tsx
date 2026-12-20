import { useState } from "react";
import { formatCost, formatMs, formatPercent } from "../lib/format";
import type { DecisionView, OptionView, QuestionView } from "../lib/types";
import { EN, useI18n, type MessageKey, type Translator } from "../lib/i18n";
import { Icon } from "./Icon";

const COLLAPSED_OPTIONS = 6;

/** "jev" → JEV, "local-llm" → Local model, "clef" → Clef (local); the stub test double is labelled as such. */
export function engineLabel(engine: string | null | undefined, tr: Translator = EN): string {
  if (!engine) return tr.t("run.dec.unknownEngine");
  const names: Record<string, string> = { jev: "JEV", "jev-openrouter": "JEV", "jev-typesafe": "JEV", "local-llm": tr.t("run.dec.localModel"), clef: tr.t("run.dec.clefLocal"), stub: tr.t("run.dec.stub") };
  return engine
    .split("+")
    .map((part) => names[part] ?? part)
    .join(" → ");
}

const PURPOSES: Record<string, MessageKey> = {
  target: "run.dec.purpose.target",
  verify: "run.dec.purpose.verify",
  semantic: "run.dec.purpose.semantic",
  visual: "run.dec.purpose.visual",
};

function OptionRow({ option, chosen, questionId }: { option: OptionView; chosen: boolean; questionId: string }) {
  const { t } = useI18n();
  const value = option.probability ?? 0;
  return (
    <li className={`option${chosen ? " option-chosen" : ""}`} data-testid={`option-${questionId}-${option.id}`}>
      <span className="option-mark" aria-hidden="true">
        {chosen ? <Icon name="check" size={13} /> : null}
      </span>
      <span className="option-label">
        <code className="option-id">{option.id}</code>
        {option.label ? <span className="option-text">{option.label}</span> : null}
        {chosen ? <>{" "}<span className="visually-hidden">{t("run.dec.chosen")}</span></> : null}
      </span>
      <span
        className="meter"
        role="meter"
        aria-label={t("run.dec.probability", { option: option.id })}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(value * 100)}
        aria-valuetext={formatPercent(option.probability)}
      >
        <span className="meter-fill" style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
      </span>
      <span className="option-pct">{formatPercent(option.probability)}</span>
    </li>
  );
}

function Question({ question }: { question: QuestionView }) {
  const { t } = useI18n();
  const [expanded, setExpanded] = useState(false);
  const options = expanded ? question.options : question.options.slice(0, COLLAPSED_OPTIONS);
  const hidden = question.options.length - options.length;
  return (
    <section className="question" aria-label={t("run.dec.question", { id: question.id })}>
      <header className="question-head">
        <code>{question.id}</code>
        <span className="question-type">{question.type}</span>
        <span className="question-answer">
          {t("run.dec.answer")} <strong>{question.answer ?? t("run.dec.none")}</strong>
          {question.confidence !== null ? <span className="muted">{t("run.dec.at", { percent: formatPercent(question.confidence) })}</span> : null}
        </span>
      </header>
      {question.instructions ? <p className="question-text">{question.instructions}</p> : null}
      {question.options.length > 0 ? (
        <ul className="options">
          {options.map((option) => (
            <OptionRow key={option.id} option={option} chosen={option.id === question.answer} questionId={question.id} />
          ))}
        </ul>
      ) : null}
      {hidden > 0 || expanded ? (
        <button type="button" className="link-button" onClick={() => setExpanded(!expanded)} aria-expanded={expanded}>
          {expanded ? t("run.dec.fewer") : t("run.dec.all", { count: question.options.length })}
        </button>
      ) : null}
    </section>
  );
}

function Decision({ decision, number }: { decision: DecisionView; number: number }) {
  const i18n = useI18n();
  const { t } = i18n;
  const purpose = PURPOSES[decision.purpose ?? ""];
  return (
    <article className="decision" aria-label={t("run.dec.decisionN", { number })}>
      <header className="decision-head">
        <span className="decision-title">
          {number}. {purpose ? t(purpose) : (decision.purpose ?? t("run.dec.decision"))}
          {decision.attempt > 0 ? <span className="muted">{t("run.dec.retry", { attempt: decision.attempt })}</span> : null}
        </span>
        <span className={`engine engine-${(decision.engine ?? "unknown").split("+")[0]}`}>{engineLabel(decision.answered_by ?? decision.engine, i18n)}</span>
      </header>
      <dl className="facts">
        <div>
          <dt>{t("run.dec.model")}</dt>
          <dd className="mono">{decision.model ?? "–"}</dd>
        </div>
        <div>
          <dt>{t("run.dec.latency")}</dt>
          <dd>{formatMs(decision.latency_ms)}</dd>
        </div>
        <div>
          <dt>{t("run.dec.cost")}</dt>
          <dd>{formatCost(decision.cost_usd)}</dd>
        </div>
        <div>
          <dt>{t("run.dec.rows")}</dt>
          <dd>{decision.rows ?? "–"}</dd>
        </div>
        {decision.cached ? (
          <div>
            <dt>{t("run.dec.cache")}</dt>
            <dd>{t("run.dec.cacheHit")}</dd>
          </div>
        ) : null}
      </dl>
      {decision.step?.text ? (
        <p className="decision-step">
          <span className="muted">{t("run.dec.readAs")}</span> <strong>{decision.step.kind ?? "?"}</strong>
          {decision.step.target ? (
            <>
              {" "}
              {t("run.dec.on")} <q>{decision.step.target}</q>
            </>
          ) : null}
        </p>
      ) : null}
      {decision.fallback ? (
        <p className="callout callout-warn" role="note">
          <Icon name="alert" size={14} /> {t("run.dec.fallback", { reason: decision.fallback })}
        </p>
      ) : null}
      {decision.calls.length > 1 ? (
        <ol className="calls" aria-label={t("run.dec.calls")}>
          {decision.calls.map((call, offset) => (
            <li key={offset}>
              {engineLabel(call.engine, i18n)}
              {call.images ? t("run.dec.withShot") : ""} · {formatMs(call.latency_ms)}
              {call.confidence !== undefined && call.confidence !== null ? ` · ${formatPercent(call.confidence)}` : ""}
              {call.error ? <span className="text-fail"> · {call.error}</span> : null}
            </li>
          ))}
        </ol>
      ) : null}
      {decision.questions.map((question) => (
        <Question key={question.id} question={question} />
      ))}
    </article>
  );
}

export function DecisionInspector({ decisions, loading = false, error = null }: { decisions: DecisionView[] | undefined; loading?: boolean; error?: string | null }) {
  const { t } = useI18n();
  if (error) return <p className="callout callout-fail">{t("run.dec.error", { message: error })}</p>;
  if (loading && !decisions) return <p className="muted">{t("run.dec.loading")}</p>;
  if (!decisions || decisions.length === 0) {
    return <p className="empty-note">{t("run.dec.empty")}</p>;
  }
  return (
    <div className="decisions">
      {decisions.map((decision, offset) => (
        <Decision key={offset} decision={decision} number={offset + 1} />
      ))}
    </div>
  );
}
