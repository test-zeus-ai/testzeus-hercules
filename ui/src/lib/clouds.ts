// Pure helpers for the test clouds: status text, what blocks a cloud run, the request body and
// bundle link for one, labels and polling for the cloud runs of a run.

import { EN, type MessageKey, type Translator } from "./i18n";
import type { Cloud, CloudId, CloudRun, CloudRunOptions, CloudRunStatus } from "./types";

export type CloudKind = "web" | "mobile";

/** Cloud run statuses that will not change again. */
export const CLOUD_RUN_FINAL: ReadonlySet<CloudRunStatus> = new Set(["passed", "failed", "error", "cancelled"]);

/** Poll cadence while a cloud run is starting or running (as for live local runs). */
export const CLOUD_RUN_POLL_MS = 1500;

export const isCloudRunActive = (run: Pick<CloudRun, "status">): boolean => !CLOUD_RUN_FINAL.has(run.status);

/** How often to refresh a list of cloud runs: while any is active, else not at all. */
export function cloudRunsPollInterval(runs: ReadonlyArray<Pick<CloudRun, "status">> | undefined): number | false {
  return runs?.some(isCloudRunActive) ? CLOUD_RUN_POLL_MS : false;
}

/** A short monogram for the text logo of a cloud ("BrowserStack" → "BS", "TestMu AI" → "TM"). */
export function cloudMonogram(name: string): string {
  const capitals = name.replace(/\s+AI$/i, "").match(/[A-Z]/g) ?? [];
  const letters = capitals.length >= 2 ? capitals.slice(0, 2).join("") : name.replace(/[^A-Za-z]/g, "").slice(0, 2);
  return letters.toUpperCase();
}

/** "Connected as alice · from environment", "Connected to https://farm · saved in Hercules" (a farm), "Not connected". */
export function connectionLabel(cloud: Pick<Cloud, "connected" | "source" | "username"> & { self_hosted?: boolean }, tr: Translator = EN): string {
  if (!cloud.connected) return tr.t("setup.cloud.notConnected");
  const who = cloud.username ? tr.t(cloud.self_hosted ? "setup.cloud.connectedTo" : "setup.cloud.connectedAs", { user: cloud.username }) : tr.t("setup.cloud.connected");
  return cloud.source === "env" ? tr.t("setup.cloud.fromEnv", { who }) : who;
}

/** Why a test of this kind cannot run on the cloud from here, or null when it can. */
export function cloudRunBlocker(cloud: Cloud, kind: CloudKind, egressAllows: boolean, tr: Translator = EN): string | null {
  if (!egressAllows && !cloud.local_policy_ok) return tr.t("setup.cloud.blockLocal");
  if (!cloud.connected) return cloud.problem ?? tr.t("setup.cloud.notYet");
  return kind === "mobile" ? cloud.mobile_ready : cloud.web_ready;
}

/** The first cloud a test of this kind can run on, else the first cloud (Hearth, the free self-hosted farm, is listed first). */
export function defaultCloud(clouds: readonly Cloud[], kind: CloudKind, egressAllows: boolean): CloudId | null {
  return (clouds.find((cloud) => cloudRunBlocker(cloud, kind, egressAllows) === null) ?? clouds[0])?.id ?? null;
}

export interface CloudRunForm {
  browser: string;
  os: string;
  device: string;
  platformVersion: string;
}

/** browser "": the run's own browser (Chrome for a Chromium run), which the daemon fills in. */
export const EMPTY_CLOUD_RUN_FORM: CloudRunForm = { browser: "", os: "windows", device: "", platformVersion: "" };

// The daemon's own limits for these fields: checked here so a typo is caught before the request.
const DEVICE = /^[A-Za-z0-9 ._()+-]{1,80}$/;
const VERSION = /^[A-Za-z0-9._-]{1,20}$/;

export function validateCloudRunForm(form: CloudRunForm, kind: CloudKind, tr: Translator = EN): Partial<Record<keyof CloudRunForm, string>> {
  const errors: Partial<Record<keyof CloudRunForm, string>> = {};
  if (kind !== "mobile") return errors;
  const device = form.device.trim();
  const version = form.platformVersion.trim();
  if (device && !DEVICE.test(device)) errors.device = tr.t("setup.cloud.valDevice");
  if (version && !VERSION.test(version)) errors.platformVersion = tr.t("setup.cloud.valVersion");
  return errors;
}

/** The options sent for a cloud run: browser and OS for web; device and version (when set) for an app. */
export function cloudRunOptions(form: CloudRunForm, kind: CloudKind): CloudRunOptions {
  if (kind === "web") return form.browser ? { browser: form.browser, os: form.os } : { os: form.os };
  const options: CloudRunOptions = {};
  if (form.device.trim()) options.device = form.device.trim();
  if (form.platformVersion.trim()) options.platform_version = form.platformVersion.trim();
  return options;
}

/** The body of `POST /api/runs/{id}/cloud-runs`. */
export function cloudRunBody(cloud: CloudId, form: CloudRunForm, kind: CloudKind): { cloud: CloudId } & CloudRunOptions {
  return { cloud, ...cloudRunOptions(form, kind) };
}

/** `GET /api/runs/{id}/cloud-bundle?…`: the exported test as a ready-to-run project for the cloud's CI. */
export function cloudBundleUrl(runId: string, cloud: CloudId, form: CloudRunForm, kind: CloudKind): string {
  const params = new URLSearchParams({ cloud });
  for (const [key, value] of Object.entries(cloudRunOptions(form, kind))) {
    if (value) params.set(key, value);
  }
  return `/api/runs/${encodeURIComponent(runId)}/cloud-bundle?${params.toString()}`;
}

/** The clouds a person is steered to first: Hearth is free and runs on their own cluster. */
export const RECOMMENDED_CLOUD: CloudId = "hearth";

/** The operating systems a cloud offers for web tests (Hearth's farm runs Linux browsers only: nothing to choose). */
export const cloudHasOsChoice = (cloud: Pick<Cloud, "self_hosted">): boolean => !cloud.self_hosted;

const BROWSER_LABELS: Record<string, string> = { chrome: "Chrome", edge: "Edge", chromium: "Chromium", firefox: "Firefox", webkit: "WebKit", safari: "Safari" };
const OS_LABELS: Record<string, string> = { windows: "Windows", macos: "macOS", linux: "Linux" };

export const browserLabel = (id: string): string => BROWSER_LABELS[id] ?? id;
export const osLabel = (id: string): string => OS_LABELS[id] ?? id;

/** "Chrome · Windows" for a web run; "Pixel 8 · 14" (or "the run's device") for an app run. */
export function cloudRunOptionsLabel(run: Pick<CloudRun, "kind" | "options">, tr: Translator = EN): string {
  const { options } = run;
  if (run.kind === "web") return [options.browser ? browserLabel(options.browser) : null, options.os ? osLabel(options.os) : null].filter(Boolean).join(" · ") || tr.t("setup.cloud.defaultBrowser");
  const parts = [options.device ?? tr.t("setup.cloud.runDevice"), options.platform_version ? tr.t("setup.cloud.version", { version: options.platform_version }) : null];
  return parts.filter(Boolean).join(" · ");
}

/** Seconds a cloud run has taken (so far, while it is active). */
export function cloudRunSeconds(run: Pick<CloudRun, "created_at" | "started_at" | "finished_at">, now: number = Date.now()): number | null {
  const start = Date.parse(run.started_at ?? run.created_at);
  if (!Number.isFinite(start)) return null;
  const end = run.finished_at ? Date.parse(run.finished_at) : now;
  return Number.isFinite(end) ? Math.max(0, (end - start) / 1000) : null;
}

const STATUS_SENTENCE: Record<CloudRunStatus, MessageKey> = {
  starting: "setup.cloud.status.starting",
  running: "setup.cloud.status.running",
  passed: "setup.cloud.status.passed",
  failed: "setup.cloud.status.failed",
  error: "setup.cloud.status.error",
  cancelled: "setup.cloud.status.cancelled",
};

/** What a screen reader hears when a cloud run changes: "BrowserStack run passed". */
export function cloudRunAnnouncement(run: Pick<CloudRun, "cloud_name" | "status">, tr: Translator = EN): string {
  const key = STATUS_SENTENCE[run.status];
  return key ? tr.t(key, { cloud: run.cloud_name }) : tr.t("setup.cloud.status.other", { cloud: run.cloud_name, status: run.status });
}
