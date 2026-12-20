import { useI18n, type MessageKey, type Translator } from "../lib/i18n";
import { Icon, type IconName } from "./Icon";

const STATUSES = new Set<string>(["queued", "starting", "running", "paused", "needs_approval", "needs_plan_approval", "passed", "failed", "error", "cancelled", "pending", "recovering", "skipped", "blocked", "unverified"]);

/** A status's label in the UI's language; an unknown status shows as it is. */
export function statusLabel(status: string, t: Translator["t"]): string {
  return STATUSES.has(status) ? t(`status.${status}` as MessageKey) : status;
}

const ICONS: Record<string, IconName> = {
  passed: "check",
  failed: "cross",
  error: "alert",
  blocked: "alert",
  cancelled: "stop",
  paused: "pause",
};

/** A status pill; colour is never the only signal (icon and text carry it too). */
export function StatusChip({ status, compact = false }: { status: string; compact?: boolean }) {
  const { t } = useI18n();
  const label = statusLabel(status, t);
  const icon = ICONS[status];
  return (
    <span className={`chip chip-${status}${compact ? " chip-compact" : ""}`} title={label}>
      {icon ? <Icon name={icon} size={12} /> : <span className="chip-dot" aria-hidden="true" />}
      {compact ? <span className="visually-hidden">{label}</span> : label}
    </span>
  );
}
