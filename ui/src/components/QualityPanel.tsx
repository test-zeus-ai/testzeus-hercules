import { useMemo, type ReactNode } from "react";
import { evidenceName, evidenceUrl } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { annotatedScreenshot, failingCount, groupFindings, impactLabel, kindLabel, pageLabel, thresholdLabel } from "../lib/quality";
import { IMPACTS, type QualityPage, type QualitySection } from "../lib/types";
import { Icon } from "./Icon";
import { FindingCard } from "./QualityFinding";
import { VisualCheck } from "./VisualCheck";

const VISIBLE_FINDINGS = 5;
const VISIBLE_PAGES = 4;
const SHOT_SIDE = 720;

/** The first `limit` items, the rest behind a keyboard-usable disclosure. */
function Collapsible({ items, limit, more, className }: { items: ReactNode[]; limit: number; more: string; className: string }) {
  const { t } = useI18n();
  const shown = items.slice(0, limit);
  const rest = items.slice(limit);
  return (
    <>
      <ul className={className}>{shown}</ul>
      {rest.length ? (
        <details className="quality-more">
          <summary>
            {t("qual.showMore", { count: rest.length, what: more })}
          </summary>
          <ul className={className}>{rest}</ul>
        </details>
      ) : null}
    </>
  );
}

function Summary({ quality }: { quality: QualitySection }) {
  const i18n = useI18n();
  const { t, tn } = i18n;
  const { counts, fail_on: failOn } = quality;
  const failing = failOn ? failingCount(counts, failOn) : 0;
  return (
    <>
      <dl className="quality-counts">
        {IMPACTS.map((impact) => (
          <div key={impact} className={`quality-count impact-${impact}${counts[impact] ? "" : " quality-count-zero"}`}>
            <dt>{impactLabel(impact, i18n)}</dt>
            <dd>{counts[impact]}</dd>
          </div>
        ))}
        <div className="quality-count">
          <dt>{t("qual.fixes")}</dt>
          <dd>
            {counts.fixes} <span className="quality-count-detail">{t("qual.verified", { count: counts.verified_fixes })}</span>
          </dd>
        </div>
        <div className="quality-count">
          <dt>{t("qual.pages")}</dt>
          <dd>{counts.pages}</dd>
        </div>
      </dl>
      {failOn ? (
        failing > 0 ? (
          <p className="callout callout-fail">
            <Icon name="cross" size={14} /> {tn("qual.failing", failing, { threshold: thresholdLabel(failOn, i18n) })}
          </p>
        ) : (
          <p className="callout callout-note">
            <Icon name="check" size={14} /> {t("qual.noneFailing", { threshold: thresholdLabel(failOn, i18n) })}
          </p>
        )
      ) : (
        <p className="muted small">{t("qual.reportOnly")}</p>
      )}
    </>
  );
}

function PageEntry({ runId, page }: { runId: string; page: QualityPage }) {
  const i18n = useI18n();
  const { t, tn } = i18n;
  const shot = annotatedScreenshot(page);
  const files = page.evidence.filter((ref) => ref !== shot);
  const where = pageLabel(page, i18n);
  return (
    <li className="quality-page">
      <div className="quality-page-head">
        <strong>{where}</strong>
        <span className="tag">{kindLabel(page.kind, i18n)}</span>
        <span className="muted small">
          {tn("qual.pageFindings", page.findings.length)}
          {page.fixes.length ? tn("qual.pageFixes", page.fixes.length) : ""}
        </span>
      </div>
      <p className="muted small quality-url">
        {page.title ? `${page.title} · ` : ""}
        <span className="mono">{page.url}</span>
      </p>
      {page.error ? (
        <p className="callout callout-fail">
          <Icon name="alert" size={14} /> {t("qual.checkError", { error: page.error })}
        </p>
      ) : null}
      {page.not_scanned.length ? (
        <div className="callout callout-note" role="note">
          <span>{t("qual.notScanned")}</span>
          <ul className="quality-missing">
            {page.not_scanned.map((frame) => (
              <li key={frame} className="mono">
                {frame}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {shot ? (
        <figure className="quality-shot">
          <a href={evidenceUrl(runId, shot)} target="_blank" rel="noopener" title={t("qual.openFull")}>
            <img src={`${evidenceUrl(runId, shot)}?max_side=${SHOT_SIDE}`} alt={t("qual.shotAlt", { where: where.toLowerCase() })} loading="lazy" decoding="async" />
          </a>
          <figcaption className="muted small">{t("qual.shotCaption")}</figcaption>
        </figure>
      ) : null}
      {files.length ? (
        <ul className="evidence-links">
          {files.map((ref) => (
            <li key={ref}>
              <a href={evidenceUrl(runId, ref)} target="_blank" rel="noopener">
                <Icon name={/\.(jpe?g|png)$/i.test(ref) ? "image" : "link"} size={13} /> {evidenceName(ref)}
              </a>
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

/** Accessibility, visual and layout results of a run: findings by impact with their fixes, then each page checked. */
export function QualityPanel({ runId, quality }: { runId: string; quality: QualitySection }) {
  const i18n = useI18n();
  const { t, tn } = i18n;
  const groups = useMemo(() => groupFindings(quality.pages), [quality.pages]);
  const visualPages = quality.pages.map((page, index) => ({ page, index })).filter(({ page }) => page.visual);
  return (
    <section className="panel panel-quality" aria-labelledby="quality-title">
      <div className="panel-head">
        <h2 id="quality-title">
          <Icon name="eye" size={16} /> {t("qual.title")}
        </h2>
        <span className="run-chips">
          {quality.a11y ? <span className="tag">{kindLabel("a11y", i18n)}</span> : null}
          {quality.visual ? <span className="tag">{kindLabel("visual", i18n)}</span> : null}
        </span>
      </div>
      <Summary quality={quality} />

      <section className="quality-section" aria-labelledby="quality-findings-title">
        <h3 id="quality-findings-title">{t("qual.findings")}</h3>
        {groups.length === 0 ? (
          <p className="empty-note">{tn("qual.noFindings", quality.pages.length)}</p>
        ) : (
          groups.map((group) => (
            <section key={group.impact} className="quality-group" aria-labelledby={`quality-group-${group.impact}`}>
              <h4 id={`quality-group-${group.impact}`}>
                {impactLabel(group.impact, i18n)} <span className="muted">· {group.findings.length}</span>
              </h4>
              <Collapsible
                className="finding-list"
                limit={VISIBLE_FINDINGS}
                more={t("qual.moreFindings", { impact: impactLabel(group.impact, i18n).toLowerCase() })}
                items={group.findings.map((entry) => (
                  <li key={entry.finding.id}>
                    <FindingCard entry={entry} />
                  </li>
                ))}
              />
            </section>
          ))
        )}
      </section>

      {visualPages.length ? (
        <section className="quality-section" aria-labelledby="quality-visual-title">
          <h3 id="quality-visual-title">{t("qual.visualTitle")}</h3>
          {visualPages.map(({ page, index }) => (
            <VisualCheck key={index} runId={runId} page={page} headingId={`quality-visual-${index}`} />
          ))}
        </section>
      ) : null}

      <section className="quality-section" aria-labelledby="quality-pages-title">
        <h3 id="quality-pages-title">{t("qual.pagesChecked")}</h3>
        <Collapsible className="quality-pages" limit={VISIBLE_PAGES} more={t("qual.morePages")} items={quality.pages.map((page, index) => <PageEntry key={index} runId={runId} page={page} />)} />
      </section>
    </section>
  );
}
