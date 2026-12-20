import { formatPercent } from "../lib/format";
import { useI18n } from "../lib/i18n";
import { formatValue, humanKey, impactLabel, kindLabel, methodLabel, pageLabel, safeHref, type GroupedFinding } from "../lib/quality";
import type { FixSuggestion, Impact } from "../lib/types";
import { Icon } from "./Icon";
import { Snippet } from "./Snippet";

export function ImpactChip({ impact }: { impact: Impact }) {
  const i18n = useI18n();
  return <span className={`chip impact impact-${impact}`}>{impactLabel(impact, i18n)}</span>;
}

function Measurements({ label, values }: { label: string; values: Record<string, unknown> }) {
  const i18n = useI18n();
  const entries = Object.entries(values);
  if (!entries.length) return null;
  return (
    <div className="measured">
      <span className="measured-label">{label}</span>
      <dl className="measured-values">
        {entries.map(([key, value]) => (
          <div key={key}>
            <dt>{humanKey(key)}</dt>
            <dd className="mono">{formatValue(value, i18n)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function VerifiedBadge({ verified }: { verified: boolean }) {
  const { t } = useI18n();
  return verified ? (
    <span className="chip chip-passed" title={t("qual.fixVerifiedTitle")}>
      <Icon name="check" size={12} /> {t("qual.fixVerified")}
    </span>
  ) : (
    <span className="chip chip-fix-unverified" title={t("qual.fixUnverifiedTitle")}>
      <Icon name="alert" size={12} /> {t("qual.fixUnverified")}
    </span>
  );
}

function FixCard({ fix, findingSelector, rule }: { fix: FixSuggestion; findingSelector: string; rule: string }) {
  const i18n = useI18n();
  const { t } = i18n;
  const extra = Object.entries(fix.changes).filter(([key, value]) => !(key === fix.property_or_attr && value === fix.suggested));
  return (
    <div className={`fix${fix.verified ? " fix-verified" : " fix-unverified"}`}>
      <div className="fix-head">
        <span className="fix-title">{t("qual.suggestedFix")}</span>
        <VerifiedBadge verified={fix.verified} />
        <span className="muted small">
          {methodLabel(fix.method, i18n)} · {t("qual.confidence", { percent: formatPercent(fix.confidence) })}
        </span>
      </div>
      <p className="fix-change">
        <code>{fix.property_or_attr}</code>
        {fix.state ? <span className="muted"> ({fix.state})</span> : null}:{" "}
        {fix.current !== null ? (
          <>
            <code className="fix-current">{fix.current}</code>
            <span aria-hidden="true"> → </span>
            {" "}
            <span className="visually-hidden">{t("qual.to")}</span>{" "}
          </>
        ) : null}
        <code className="fix-suggested">{fix.suggested}</code>
      </p>
      {extra.length ? (
        <ul className="fix-changes">
          {extra.map(([key, value]) => (
            <li key={key}>
              <code>{key}</code>: <code>{value}</code>
            </li>
          ))}
        </ul>
      ) : null}
      {fix.target_selector && fix.target_selector !== findingSelector ? (
        <p className="small">
          {t("qual.applyTo")} <code>{fix.target_selector}</code>
        </p>
      ) : null}
      {fix.after_fix ? <Measurements label={t("qual.afterFix")} values={fix.after_fix} /> : null}
      {fix.likely_file ? (
        <p className="small">
          {t("qual.likelyIn")} <code>{fix.likely_file}</code>
        </p>
      ) : null}
      {fix.rationale ? <p className="fix-rationale small">{fix.rationale}</p> : null}
      {!fix.verified ? <p className="small fix-warning">{t("qual.fixWarning")}</p> : null}
      {fix.snippet ? <Snippet text={fix.snippet} label={t("qual.fixFor", { rule })} /> : null}
    </div>
  );
}

/** One finding (seen on one or more pages) with what was measured and the fixes suggested. */
export function FindingCard({ entry }: { entry: GroupedFinding }) {
  const i18n = useI18n();
  const { t } = i18n;
  const { finding, occurrences, fixes } = entry;
  const help = safeHref(finding.help_url);
  return (
    <article className={`finding finding-${finding.impact}`} aria-label={t("qual.findingLabel", { impact: impactLabel(finding.impact, i18n), rule: finding.rule, element: finding.element_desc || finding.selector })}>
      <header className="finding-head">
        <ImpactChip impact={finding.impact} />
        <code className="finding-rule">{finding.rule}</code>
        {finding.wcag ? (
          <span className="tag">
            WCAG {finding.wcag}
            {finding.level !== "none" ? ` · ${finding.level}` : ""}
          </span>
        ) : finding.level !== "none" ? (
          <span className="tag">{t("qual.level", { level: finding.level })}</span>
        ) : null}
        <span className="tag">{kindLabel(finding.kind, i18n)}</span>
      </header>
      <p className="finding-message">{finding.message}</p>
      <p className="finding-element small">
        {finding.element_desc ? <span>{finding.element_desc} </span> : null}
        <code>{finding.selector}</code>
        {finding.frame_path.length ? (
          <span className="muted">
            {" "}
            {t("qual.inFrame")} <code>{finding.frame ?? finding.frame_path.join(" › ")}</code>
          </span>
        ) : null}
      </p>
      {finding.measured ? <Measurements label={t("qual.measured")} values={finding.measured} /> : null}
      {finding.hints.length ? (
        <ul className="finding-hints small">
          {finding.hints.map((hint) => (
            <li key={hint}>{hint}</li>
          ))}
        </ul>
      ) : null}
      <p className="finding-where small muted">
        {t("qual.foundOn")}{" "}
        {occurrences.map((occurrence, offset) => (
          <span key={`${occurrence.pageIndex}-${offset}`}>
            {offset > 0 ? ", " : ""}
            <span title={occurrence.page.url}>{pageLabel(occurrence.page, i18n).toLowerCase()}</span>
            {occurrence.box !== null ? t("qual.box", { box: occurrence.box }) : ""}
          </span>
        ))}
        {help ? (
          <>
            {" · "}
            <a href={help} target="_blank" rel="noopener noreferrer">
              {t("qual.ruleRef")} <span className="visually-hidden">{t("qual.ruleRefHidden", { rule: finding.rule })}</span>
            </a>
          </>
        ) : null}
      </p>
      {fixes.length ? (
        fixes.map((fix, offset) => <FixCard key={offset} fix={fix} findingSelector={finding.selector} rule={finding.rule} />)
      ) : (
        <p className="small muted">{t("qual.noFix")}</p>
      )}
    </article>
  );
}
