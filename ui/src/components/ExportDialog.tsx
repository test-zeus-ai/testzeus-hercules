import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { ExportFormat, ExportView } from "../lib/types";
import { useI18n, type MessageKey } from "../lib/i18n";
import { Icon } from "./Icon";
import { Modal } from "./Modal";
import { Snippet } from "./Snippet";

// Framework names stay as they are; a label that is a key ("run.exp.spec") is a word to translate.
type FormatOption = { id: ExportFormat; label: string; hint: MessageKey };
const SPEC: FormatOption = { id: "spec", label: "run.exp.spec", hint: "run.exp.specHint" };
const WEB_FORMATS: ReadonlyArray<FormatOption> = [
  { id: "playwright-ts", label: "Playwright (TypeScript)", hint: "run.exp.pwTsHint" },
  { id: "playwright-py", label: "pytest (Python)", hint: "run.exp.pwPyHint" },
  SPEC,
];
/** A native app run (on a device) exports as Appium code, never as Playwright. */
const APP_FORMATS: ReadonlyArray<FormatOption> = [
  { id: "appium-py", label: "Appium (pytest)", hint: "run.exp.appiumHint" },
  SPEC,
];

/** The last path segment of a suggested file name, for the download. */
export function downloadName(filename: string): string {
  return filename.split("/").pop() || "hercules-export.txt";
}

function Download({ text, filename }: { text: string; filename: string }) {
  const { t } = useI18n();
  const [href, setHref] = useState<string | null>(null);
  useEffect(() => {
    if (typeof URL.createObjectURL !== "function") return undefined;
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    setHref(url);
    return () => URL.revokeObjectURL(url);
  }, [text]);
  if (!href) return null;
  return (
    <a className="button button-small" href={href} download={downloadName(filename)}>
      <Icon name="save" size={13} /> {t("run.exp.download", { name: downloadName(filename) })}
    </a>
  );
}

/** "Export as code" for a passed run: pick a format, read the generated test, copy or download it. */
export function ExportDialog({ runId, native = false, onClose }: { runId: string; native?: boolean; onClose: () => void }) {
  const { t } = useI18n();
  const formatLabel = (label: string) => (label.startsWith("run.") ? t(label as MessageKey) : label);
  const FORMATS = native ? APP_FORMATS : WEB_FORMATS;
  const [format, setFormat] = useState<ExportFormat>(FORMATS[0].id);
  const exported = useQuery({
    queryKey: ["export", runId, format],
    queryFn: () => api<ExportView>(`/api/runs/${encodeURIComponent(runId)}/export?format=${encodeURIComponent(format)}`),
    staleTime: Infinity,
    retry: false,
  });
  const view = exported.data;
  return (
    <Modal title={t("run.exp.title")} onClose={onClose} wide>
      <div className="export-dialog">
        <div className="segmented" role="group" aria-label={t("run.exp.format")}>
          {FORMATS.map((item) => (
            <button key={item.id} type="button" className={`segment${format === item.id ? " segment-on" : ""}`} aria-pressed={format === item.id} title={t(item.hint)} onClick={() => setFormat(item.id)}>
              {formatLabel(item.label)}
            </button>
          ))}
        </div>
        {exported.isPending ? <p className="muted">{t("run.exp.generating")}</p> : null}
        {exported.isError ? (
          <p className="callout callout-fail" role="alert">
            {(exported.error as Error).message}
          </p>
        ) : null}
        {view ? (
          <>
            <p className="muted small">{view.guidance}</p>
            <div className="export-meta">
              <span>
                {t("run.exp.suggested")} <span className="mono">{view.filename}</span>
              </span>
              <span>
                {t("run.exp.stepsOf", { exported: view.steps_exported, total: view.steps_total })}
              </span>
              <Download text={view.code} filename={view.filename} />
            </div>
            {view.env.length ? (
              <ul className="export-env" aria-label={t("run.exp.env")}>
                {view.env.map((item) => (
                  <li key={item.name}>
                    <span className="mono">{item.name}</span> <span className="muted">({item.required ? t("run.exp.required") : t("run.exp.optional")}): {item.purpose}</span>
                  </li>
                ))}
              </ul>
            ) : null}
            {view.notes.length ? (
              <div className="callout callout-note">
                <strong>{t("run.exp.review")}</strong>
                <ul className="export-notes">
                  {view.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <div className="export-code">
              <Snippet text={view.code} label={t("run.exp.codeLabel", { format: formatLabel(FORMATS.find((item) => item.id === view.format)?.label ?? "run.exp.exported") })} />
            </div>
          </>
        ) : null}
      </div>
    </Modal>
  );
}
