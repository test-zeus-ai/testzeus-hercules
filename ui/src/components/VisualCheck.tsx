import { evidenceUrl } from "../lib/api";
import { formatPercent } from "../lib/format";
import { useI18n, type MessageKey, type Translator } from "../lib/i18n";
import { classificationLabel, formatRatio, pageLabel } from "../lib/quality";
import type { QualityPage, QualityVisual } from "../lib/types";
import { Icon } from "./Icon";

const IMAGE_ORDER = ["before", "after", "diff"];
const IMAGE_CAPTIONS: Record<string, MessageKey> = { before: "qual.visual.baseline", after: "qual.visual.thisRun", diff: "qual.visual.diff" };
const PREVIEW_SIDE = 900;

function imageAlt(name: string, page: QualityPage, baseline: string, tr: Translator): string {
  const where = pageLabel(page, tr).toLowerCase();
  if (name === "before") return tr.t("qual.visual.altBefore", { baseline, where });
  if (name === "after") return tr.t("qual.visual.altAfter", { where });
  if (name === "diff") return tr.t("qual.visual.altDiff", { where });
  return tr.t("qual.visual.altOther", { name, where });
}

function orderedImages(images: Record<string, string>): Array<[string, string]> {
  return Object.entries(images).sort(([a], [b]) => {
    const rank = (name: string) => (IMAGE_ORDER.includes(name) ? IMAGE_ORDER.indexOf(name) : IMAGE_ORDER.length);
    return rank(a) - rank(b) || a.localeCompare(b);
  });
}

function VisualFacts({ visual }: { visual: QualityVisual }) {
  const i18n = useI18n();
  const { t } = i18n;
  const classification = visual.classification;
  return (
    <dl className="visual-facts">
      <div>
        <dt>{t("qual.visual.changedPixels")}</dt>
        <dd>
          {formatRatio(visual.diff_ratio)} <span className="muted small">{t("qual.visual.threshold", { ratio: formatRatio(visual.threshold) })}</span>
        </dd>
      </div>
      <div>
        <dt>{t("qual.visual.result")}</dt>
        <dd>
          {visual.created ? (
            <span className="chip chip-pending">{t("qual.visual.newBaseline")}</span>
          ) : visual.changed ? (
            <span className="chip chip-failed">
              <Icon name="alert" size={12} /> {t("qual.visual.changed")}
            </span>
          ) : (
            <span className="chip chip-passed">
              <Icon name="check" size={12} /> {t("qual.visual.within")}
            </span>
          )}
        </dd>
      </div>
      <div>
        <dt>{t("qual.visual.regions")}</dt>
        <dd>{visual.regions.length}</dd>
      </div>
      {classification ? (
        <div>
          <dt>{t("qual.visual.classified")}</dt>
          <dd>
            {classificationLabel(classification.label, i18n)} <span className="muted small">{formatPercent(classification.confidence)} · {classification.engine}</span>
          </dd>
        </div>
      ) : visual.note ? (
        <div>
          <dt>{t("qual.visual.notClassified")}</dt>
          <dd>{visual.note}</dd>
        </div>
      ) : null}
    </dl>
  );
}

/** A page's visual comparison against its baseline: verdict, style changes, missing elements, images. */
export function VisualCheck({ runId, page, headingId }: { runId: string; page: QualityPage; headingId: string }) {
  const i18n = useI18n();
  const { t } = i18n;
  const visual = page.visual;
  if (!visual) return null;
  const images = orderedImages(visual.images);
  return (
    <article className="visual-check" aria-labelledby={headingId}>
      <h4 id={headingId}>
        {pageLabel(page, i18n)} · {t("qual.visual.heading")} <span className="mono">{visual.baseline}</span>
      </h4>
      <p className="muted small quality-url">
        {page.title ? `${page.title} · ` : ""}
        <span className="mono">{page.url}</span>
      </p>
      {visual.created ? (
        <p className="callout callout-note" role="note">
          <Icon name="image" size={14} /> {t("qual.visual.createdBefore")} <strong className="mono">{visual.baseline}</strong>
          {t("qual.visual.createdAfter")}
        </p>
      ) : null}
      <VisualFacts visual={visual} />
      {visual.style_deltas.length ? (
        <div className="table-wrap">
          <table className="table quality-table">
            <caption className="visually-hidden">{t("qual.visual.styleCaption")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("qual.visual.element")}</th>
                <th scope="col">{t("qual.visual.property")}</th>
                <th scope="col">{t("qual.visual.before")}</th>
                <th scope="col">{t("qual.visual.after")}</th>
              </tr>
            </thead>
            <tbody>
              {visual.style_deltas.map((delta) => (
                <tr key={`${delta.key}-${delta.property}`}>
                  <td className="mono">{delta.selector}</td>
                  <td className="mono">{delta.property}</td>
                  <td className="mono">{delta.before}</td>
                  <td className="mono">{delta.after}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {visual.missing.length ? (
        <div className="callout callout-warn">
          <span>
            <Icon name="alert" size={14} /> {t("qual.visual.missing")}
          </span>
          <ul className="quality-missing">
            {visual.missing.map((name) => (
              <li key={name} className="mono">
                {name}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {images.length ? (
        <div className="visual-images">
          {images.map(([name, ref]) => (
            <figure key={name} className="visual-image">
              <a href={evidenceUrl(runId, ref)} target="_blank" rel="noopener" title={t("qual.openFull")}>
                <img src={`${evidenceUrl(runId, ref)}?max_side=${PREVIEW_SIDE}`} alt={imageAlt(name, page, visual.baseline, i18n)} loading="lazy" decoding="async" />
              </a>
              <figcaption>{IMAGE_CAPTIONS[name] ? t(IMAGE_CAPTIONS[name]) : name}</figcaption>
            </figure>
          ))}
        </div>
      ) : null}
    </article>
  );
}
