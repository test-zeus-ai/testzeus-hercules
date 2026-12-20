import { useEffect, useRef, useState } from "react";
import { evidenceUrl } from "../lib/api";
import type { ApprovalRequest } from "../lib/timeline";
import { useI18n, type MessageKey } from "../lib/i18n";
import { Icon } from "./Icon";

export type Decision = "approve" | "reject" | "edit";

const TITLES: Record<string, MessageKey> = {
  destructive: "run.appr.destructive",
  recovery_exhausted: "run.appr.recovery",
  draft: "run.appr.draft",
};

const HELP: Record<string, MessageKey> = {
  destructive: "run.appr.destructiveHelp",
  recovery_exhausted: "run.appr.recoveryHelp",
  draft: "run.appr.draftHelp",
};

interface Props {
  runId: string;
  approval: ApprovalRequest;
  /** The step's current text, the starting point of an edit. */
  stepText: string;
  onDecide: (decision: Decision, stepText?: string) => void;
  busy?: boolean;
  error?: string | null;
}

/** The question a running run waits on, with its screenshot and the three answers. */
/** Identifies one question: its id, or (from an older daemon without ids) what it asks about. */
export function approvalKey(approval: ApprovalRequest): string {
  return approval.id ?? `${approval.kind}:${approval.step ?? ""}:${approval.reason}`;
}

export function ApprovalCard({ runId, approval, stepText, onDecide, busy = false, error = null }: Props) {
  const { t } = useI18n();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(stepText);
  const [announcement, setAnnouncement] = useState("");
  const key = approvalKey(approval);
  const title = t(TITLES[approval.kind] ?? "run.appr.default");
  const stepName = approval.step ? t("run.appr.atStep", { step: approval.step }) : t("run.appr.theRun");

  // A new question starts a fresh edit; a refreshed step text of the same question does not
  // wipe what the tester is typing (the text is read once, when the question arrives).
  const latestText = useRef(stepText);
  latestText.current = stepText;
  useEffect(() => {
    setEditing(false);
    setText(latestText.current);
    // Set after mount, so the (already present, empty) live region announces it.
    setAnnouncement(t("run.appr.announce", { where: stepName, title }));
  }, [key, stepName, title]);

  // Until the tester starts editing, follow the latest step text.
  useEffect(() => {
    if (!editing) setText(stepText);
  }, [stepText, editing]);

  return (
    <section className="approval-card" aria-labelledby="approval-title">
      <p className="visually-hidden" aria-live="assertive" aria-atomic="true">
        {announcement}
      </p>
      <div className="approval-body">
        <p className="approval-eyebrow">
          <Icon name="alert" size={14} /> {t("run.appr.waiting", { where: stepName })}
        </p>
        <h2 id="approval-title">{title}</h2>
        <p className="approval-reason">{approval.reason}</p>
        {approval.action ? <p className="approval-action mono">{approval.action}</p> : null}
        <p className="muted small">
          {t(HELP[approval.kind] ?? "run.appr.defaultHelp")}
          {approval.timeoutS ? t("run.appr.timeout", { minutes: Math.round(approval.timeoutS / 60) || 1 }) : ""}
        </p>
        {editing ? (
          <div className="approval-edit">
            <label htmlFor="approval-step-text" className="small">
              {t("run.appr.newText", { step: approval.step ?? "" })}
            </label>
            <textarea id="approval-step-text" rows={2} value={text} onChange={(event) => setText(event.target.value)} autoFocus />
            <div className="approval-buttons">
              <button type="button" className="button button-primary" disabled={busy || !text.trim()} onClick={() => onDecide("edit", text.trim())}>
                {t("run.appr.runEdited")}
              </button>
              <button type="button" className="button button-ghost" disabled={busy} onClick={() => setEditing(false)}>
                {t("run.appr.back")}
              </button>
            </div>
          </div>
        ) : (
          <div className="approval-buttons">
            <button type="button" className="button button-primary" disabled={busy} onClick={() => onDecide("approve")}>
              <Icon name="check" size={14} /> {t("run.appr.approve")}
            </button>
            <button type="button" className="button button-danger" disabled={busy} onClick={() => onDecide("reject")}>
              <Icon name="cross" size={14} /> {t("run.appr.reject")}
            </button>
            {approval.allowEdit ? (
              <button type="button" className="button" disabled={busy} onClick={() => setEditing(true)}>
                {t("run.appr.edit")}
              </button>
            ) : null}
          </div>
        )}
        {error ? (
          <p className="callout callout-fail" role="alert">
            {error}
          </p>
        ) : null}
      </div>
      {approval.screenshot ? (
        <a className="approval-shot" href={evidenceUrl(runId, approval.screenshot)} target="_blank" rel="noopener" title={t("run.shot.open")}>
          <img src={evidenceUrl(runId, approval.screenshot)} alt={t("run.appr.shotAlt", { step: approval.step ?? "" })} />
        </a>
      ) : null}
    </section>
  );
}
