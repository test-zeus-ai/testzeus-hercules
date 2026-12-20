import { EN, type Translator } from "./i18n";
import type { DashboardDay, DashboardPeriod } from "./types";

export type Tone = "up" | "down" | "flat";

export interface Delta {
  text: string;
  tone: Tone;
}

/** "Good morning" before noon, "Good afternoon" before six, then "Good evening". */
export function greeting(at: Date = new Date(), tr: Translator = EN): string {
  const hour = at.getHours();
  return tr.t(hour < 5 ? "greet.evening" : hour < 12 ? "greet.morning" : hour < 18 ? "greet.afternoon" : "greet.evening");
}

/** "now", "4 min ago", "2 h ago", "yesterday", then a short date (in the UI's language). */
export function relativeTime(iso: string | null | undefined, now: number = Date.now(), tr: Translator = EN): string {
  if (!iso) return "–";
  const at = new Date(iso).getTime();
  if (Number.isNaN(at)) return "–";
  const minutes = Math.round((now - at) / 60_000);
  if (minutes < 1) return tr.t("time.now");
  if (minutes < 60) return tr.t("time.minutesAgo", { count: minutes });
  const hours = Math.round(minutes / 60);
  if (hours < 24) return tr.t("time.hoursAgo", { count: hours });
  if (hours < 48) return tr.t("time.yesterday");
  return new Date(at).toLocaleDateString(tr.locale, { month: "short", day: "numeric" });
}

const flat = (tr: Translator): Delta => ({ text: tr.t("delta.same"), tone: "flat" });

/** More runs than the period before reads as up; the same count as flat. */
export function runsDelta(current: DashboardPeriod, previous: DashboardPeriod, days: number, tr: Translator = EN): Delta {
  const change = current.runs - previous.runs;
  const before = days === 7 ? tr.t("delta.weekBefore") : tr.t("delta.daysBefore", { days });
  if (!previous.runs && !current.runs) return { text: tr.t("delta.noRuns"), tone: "flat" };
  if (!previous.runs) return { text: tr.t("delta.none", { before }), tone: "flat" };
  if (!change) return { text: tr.t("delta.sameAs", { before }), tone: "flat" };
  return { text: tr.t("delta.vs", { arrow: change > 0 ? "▲" : "▼", count: Math.abs(change), before }), tone: change > 0 ? "up" : "down" };
}

/** A pass rate change in percentage points; less than one point reads as about the same. */
export function passRateDelta(current: DashboardPeriod, previous: DashboardPeriod, tr: Translator = EN): Delta {
  if (current.pass_rate === null) return { text: tr.t("delta.noFinished"), tone: "flat" };
  if (previous.pass_rate === null) return { text: tr.t("delta.passedOf", { passed: current.passed, total: current.passed + current.failed }), tone: "flat" };
  const points = Math.round((current.pass_rate - previous.pass_rate) * 100);
  if (!points) return flat(tr);
  return { text: tr.t("delta.points", { arrow: points > 0 ? "▲" : "▼", count: Math.abs(points) }), tone: points > 0 ? "up" : "down" };
}

/** Faster is better: a median within 10% of the period before reads as about the same. */
export function durationDelta(current: DashboardPeriod, previous: DashboardPeriod, tr: Translator = EN): Delta {
  if (current.median_duration_s === null) return { text: tr.t("delta.noFinished"), tone: "flat" };
  if (previous.median_duration_s === null || previous.median_duration_s === 0) return { text: tr.tn("delta.overFinished", current.finished), tone: "flat" };
  const ratio = current.median_duration_s / previous.median_duration_s - 1;
  if (Math.abs(ratio) < 0.1) return flat(tr);
  const vars = { arrow: ratio < 0 ? "▼" : "▲", percent: Math.round(Math.abs(ratio) * 100) };
  return { text: ratio < 0 ? tr.t("delta.faster", vars) : tr.t("delta.slower", vars), tone: ratio < 0 ? "up" : "down" };
}

/** The tallest day's total, for scaling the bars (at least 1, so an empty chart has no zero division). */
export function chartMax(days: DashboardDay[]): number {
  return Math.max(1, ...days.map((day) => day.passed + day.failed + day.other));
}

/** "18" for a chart day; the first day of a month as "Nov 1" (in the UI's language). */
export function dayLabel(date: string, tr: Translator = EN): string {
  const [year, month, day] = date.split("-").map(Number);
  const at = new Date(year, month - 1, day);
  return day === 1 ? at.toLocaleDateString(tr.locale, { month: "short", day: "numeric" }) : String(day);
}

export function dayTitle(day: DashboardDay, tr: Translator = EN): string {
  const [year, month, date] = day.date.split("-").map(Number);
  const when = new Date(year, month - 1, date).toLocaleDateString(tr.locale, { weekday: "short", month: "short", day: "numeric" });
  const total = day.passed + day.failed + day.other;
  if (!total) return tr.t("chart.noRuns", { when });
  return tr.tn("chart.day", total, { when, passed: day.passed, failed: day.failed, other: day.other });
}
