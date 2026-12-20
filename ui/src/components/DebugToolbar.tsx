import { useEffect, useRef } from "react";
import { availableActions, shortcutAction, type DebugAction } from "../lib/control";
import type { PausePoint } from "../lib/timeline";
import { useI18n, type MessageKey, type Translator } from "../lib/i18n";
import { Icon, type IconName } from "./Icon";

const BUTTONS: Array<{ action: DebugAction; label: MessageKey; icon: IconName; hint: MessageKey; key?: string }> = [
  { action: "pause", label: "run.debug.pause", icon: "pause", hint: "run.debug.pauseHint", key: "Space" },
  { action: "resume", label: "run.debug.resume", icon: "play", hint: "run.debug.resumeHint", key: "Space" },
  { action: "step", label: "run.debug.step", icon: "step", hint: "run.debug.stepHint", key: "N" },
  { action: "skip", label: "run.debug.skip", icon: "skip", hint: "run.debug.skipHint" },
  { action: "retry", label: "run.debug.retry", icon: "rerun", hint: "run.debug.retryHint" },
];

interface Props {
  status: string;
  pausedAt?: PausePoint | null;
  busy?: boolean;
  onAction: (action: DebugAction) => void;
}

function pausedText(point: PausePoint | null | undefined, t: Translator["t"]): string {
  if (!point?.step) return t("run.debug.paused");
  return point.where === "action" ? t("run.debug.pausedInStep", { step: point.step }) : t("run.debug.pausedBefore", { step: point.step });
}

/**
 * Pause, resume, step, skip and retry a running run. Space and N work while the focus is on the
 * page or on non-interactive content of the main region, never on a control or in a dialog.
 */
export function DebugToolbar({ status, pausedAt = null, busy = false, onAction }: Props) {
  const { t } = useI18n();
  const allowed = availableActions(status);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const scope = ref.current?.closest("main") ?? ref.current?.parentElement ?? null;
      const action = shortcutAction(event, status, scope);
      if (!action || busy) return;
      event.preventDefault();
      onAction(action);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [status, busy, onAction]);

  const paused = status === "paused";
  return (
    <div ref={ref} className={`debug-toolbar${paused ? " debug-paused" : ""}`} role="toolbar" aria-label={t("run.debug.label")}>
      <span className="debug-state" role="status">
        {paused ? (
          <>
            <Icon name="pause" size={13} /> {pausedText(pausedAt, t)}
          </>
        ) : status === "needs_approval" ? (
          t("run.debug.waiting")
        ) : (
          <>
            <span className="live-dot" aria-hidden="true" /> {t("run.debug.running")}
          </>
        )}
      </span>
      <span className="debug-buttons">
        {BUTTONS.filter((button) => (button.action === "pause" ? !paused : button.action === "resume" ? paused : true)).map((button) => (
          <button
            key={button.action}
            type="button"
            className={`button button-small${button.action === "resume" ? " button-primary" : ""}`}
            disabled={busy || !allowed.includes(button.action)}
            title={button.key ? t("run.debug.hintKey", { hint: t(button.hint), key: button.key }) : t(button.hint)}
            aria-keyshortcuts={button.key === "Space" ? "Space" : button.key}
            onClick={() => onAction(button.action)}
          >
            <Icon name={button.icon} size={13} /> {t(button.label)}
            {button.key ? <kbd className="kbd">{button.key}</kbd> : null}
          </button>
        ))}
      </span>
    </div>
  );
}
