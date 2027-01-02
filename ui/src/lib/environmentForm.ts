import { EN, type Translator } from "./i18n";
import { BASE_URL_PATTERN, BUILTIN_PLACEHOLDERS, DATA_KEY_PATTERN, PLACEHOLDER, RESERVED_PLACEHOLDERS, SECRET_NAME_PATTERN, VIEWPORT_PATTERN } from "./caseForm";
import type { FormDatum } from "./caseForm";
import { EMPTY_BROWSER_OPTIONS, browserOptionsBody, browserOptionsToForm, browserSummary, validateBrowserOptions } from "./browserOptionsForm";
import type { BrowserOptionsForm } from "./browserOptionsForm";
import type { Environment, MobileApp } from "./types";

const ENV_NAME = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const PACKAGE = /^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+$/;
const ACTIVITY = /^[A-Za-z0-9_.$]+$/;
const BUNDLE_ID = /^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;
const VERSION = /^[0-9]+(?:\.[0-9]+){0,2}$/;
const CLOUD_APP = /^(?:bs:\/\/[A-Za-z0-9_-]+|storage:(?:filename=)?[A-Za-z0-9._-]+)$/;
const APP_FILE = /\.(apk|aab|app|ipa|zip)\/?$/i;
const APPIUM_URL = /^https?:\/\/[^\s/?#@]+(?:\/[^\s?#]*)?$/;

/** What an environment tests: a web app in a desktop browser, a web app on an emulated phone, or a native app. */
export type Target = "web" | "app";

export interface EnvForm {
  name: string;
  target: Target;
  baseUrl: string;
  viewport: string;
  browser: string;
  browserOptions: BrowserOptionsForm;
  device: string;
  platform: "android" | "ios";
  app: string;
  appPackage: string;
  activity: string;
  bundleId: string;
  appDevice: string;
  platformVersion: string;
  appiumUrl: string;
  cloud: "" | "browserstack" | "saucelabs";
  variables: FormDatum[];
}

export const EMPTY_ENV: EnvForm = {
  name: "",
  target: "web",
  baseUrl: "",
  viewport: "1280x800",
  browser: "",
  browserOptions: EMPTY_BROWSER_OPTIONS,
  device: "",
  platform: "android",
  app: "",
  appPackage: "",
  activity: "",
  bundleId: "",
  appDevice: "",
  platformVersion: "",
  appiumUrl: "",
  cloud: "",
  variables: [],
};

export function environmentVariables(env: Pick<Environment, "secret_names" | "variables">): FormDatum[] {
  const rows: FormDatum[] = Object.entries(env.variables ?? {}).map(([key, value]) => (typeof value === "string" ? { key, value, secret: false } : { key, value: value.secret, secret: true }));
  for (const name of env.secret_names) {
    if (!rows.some((row) => row.key === name)) rows.push({ key: name, value: name, secret: true });
  }
  return rows;
}

export function environmentNames(env: Pick<Environment, "secret_names" | "variables"> | undefined): string[] {
  return env ? environmentVariables(env).map((row) => row.key) : [];
}

export function secretVariables(rows: FormDatum[]): string[] {
  return [...new Set(rows.filter((row) => row.secret && SECRET_NAME_PATTERN.test(row.value.trim())).map((row) => row.value.trim()))].sort();
}

export function envToForm(env: Environment): EnvForm {
  const app = env.mobile;
  return {
    ...EMPTY_ENV,
    name: env.name,
    target: app ? "app" : "web",
    baseUrl: env.base_url ?? "",
    viewport: env.viewport ?? "",
    browser: env.browser ?? "",
    browserOptions: browserOptionsToForm(env.browser_options),
    device: env.device ?? "",
    platform: app?.platform ?? "android",
    app: app?.app ?? "",
    appPackage: app?.package ?? "",
    activity: app?.activity ?? "",
    bundleId: app?.bundle_id ?? "",
    appDevice: app?.device ?? "",
    platformVersion: app?.platform_version ?? "",
    appiumUrl: app?.appium_url ?? "",
    cloud: app?.cloud ?? "",
    variables: environmentVariables(env),
  };
}

/** Problems by field; the daemon checks the same rules again (and knows the device profiles). */
export function validateEnvironment(form: EnvForm, tr: Translator = EN): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!ENV_NAME.test(form.name)) errors.name = tr.t("setup.val.name");
  const baseUrl = form.baseUrl.trim();
  if (form.target === "web" && !BASE_URL_PATTERN.test(baseUrl)) errors.baseUrl = tr.t("setup.val.baseUrl");
  if (form.target === "app" && baseUrl && !BASE_URL_PATTERN.test(baseUrl)) errors.baseUrl = tr.t("setup.val.baseUrlOptional");
  if (form.target === "web" && form.viewport.trim() && !VIEWPORT_PATTERN.test(form.viewport.trim())) errors.viewport = tr.t("setup.val.viewport");
  if (form.target === "web") Object.assign(errors, validateBrowserOptions(form.browserOptions, form.browser, tr));
  if (form.target === "web" && form.browser === "firefox" && form.device.trim()) {
    errors.device = tr.t("setup.val.firefoxDevice");
  }
  if (form.target === "app") Object.assign(errors, validateApp(form, tr));
  const keys = new Set<string>();
  form.variables.forEach((row, offset) => {
    const key = row.key.trim();
    if (!DATA_KEY_PATTERN.test(key)) errors[`variables.${offset}.key`] = tr.t("setup.val.varName");
    else if (RESERVED_PLACEHOLDERS.includes(key)) errors[`variables.${offset}.key`] = tr.t("setup.val.builtin", { key });
    else if (keys.has(key)) errors[`variables.${offset}.key`] = tr.t("setup.val.twice");
    keys.add(key);
    if (row.secret && !SECRET_NAME_PATTERN.test(row.value.trim())) errors[`variables.${offset}.value`] = tr.t("setup.val.secret");
  });
  if (!errors.baseUrl) {
    const missing = [...baseUrl.matchAll(PLACEHOLDER)].map((match) => match[1].trim()).filter((name) => !keys.has(name) && !BUILTIN_PLACEHOLDERS.includes(name));
    if (missing.length) errors.baseUrl = tr.t("setup.val.addVar", { placeholder: `{{${missing[0]}}}` });
  }
  return errors;
}

function validateApp(form: EnvForm, tr: Translator): Record<string, string> {
  const errors: Record<string, string> = {};
  const app = form.app.trim();
  const android = form.platform === "android";
  if (app && !CLOUD_APP.test(app) && (app.startsWith("/") || app.includes("..") || app.includes("://") || !APP_FILE.test(app))) {
    errors.app = tr.t("setup.val.app");
  }
  if (android && form.appPackage.trim() && !PACKAGE.test(form.appPackage.trim())) errors.appPackage = tr.t("setup.val.package");
  if (android && form.activity.trim() && !ACTIVITY.test(form.activity.trim())) errors.activity = tr.t("setup.val.activity");
  if (android && form.activity.trim() && !form.appPackage.trim()) errors.activity = tr.t("setup.val.activityPackage");
  if (!android && form.bundleId.trim() && !BUNDLE_ID.test(form.bundleId.trim())) errors.bundleId = tr.t("setup.val.bundleId");
  const named = app || (android ? form.appPackage.trim() : form.bundleId.trim());
  if (!named) errors.app = errors.app ?? (android ? tr.t("setup.val.appAndroid") : tr.t("setup.val.appIos"));
  if (form.platformVersion.trim() && !VERSION.test(form.platformVersion.trim())) errors.platformVersion = tr.t("setup.val.version");
  if (form.cloud && form.appiumUrl.trim()) errors.appiumUrl = tr.t("setup.val.cloudAppium");
  else if (form.appiumUrl.trim() && !APPIUM_URL.test(form.appiumUrl.trim())) errors.appiumUrl = tr.t("setup.val.appiumUrl");
  if (form.cloud && !app) errors.app = tr.t("setup.val.cloudApp");
  if (app && CLOUD_APP.test(app) && !form.cloud) errors.cloud = tr.t("setup.val.cloudAppId");
  return errors;
}

function mobileApp(form: EnvForm): MobileApp {
  const android = form.platform === "android";
  const value = (text: string) => text.trim() || null;
  return {
    platform: form.platform,
    app: value(form.app),
    package: android ? value(form.appPackage) : null,
    activity: android ? value(form.activity) : null,
    bundle_id: android ? null : value(form.bundleId),
    device: value(form.appDevice),
    platform_version: value(form.platformVersion),
    appium_url: form.cloud ? null : value(form.appiumUrl),
    cloud: form.cloud || null,
  };
}

/** The body of ``POST /api/environments``. */
export function environmentBody(form: EnvForm, overwrite: boolean): Record<string, unknown> {
  const web = form.target === "web";
  return {
    name: form.name,
    base_url: form.baseUrl.trim() || null,
    viewport: web ? form.viewport.trim() || null : null,
    browser: web ? form.browser || null : null,
    browser_options: web ? browserOptionsBody(form.browserOptions) : null,
    device: web ? form.device.trim() || null : null,
    mobile: web ? null : mobileApp(form),
    secret_names: [],
    variables: Object.fromEntries(form.variables.filter((row) => row.key.trim()).map((row) => [row.key.trim(), row.secret ? { secret: row.value.trim() } : row.value])),
    overwrite,
  };
}

/** One line saying where an environment's cases run, for lists. */
export function targetSummary(env: Environment, tr: Translator = EN): string {
  if (env.desktop) return tr.t("setup.summary.desktop");
  const app = env.mobile;
  if (app) {
    const name = app.package ?? app.bundle_id ?? app.app ?? tr.t("setup.summary.appFallback");
    const where = app.cloud ?? (app.device || tr.t("setup.summary.localDevice"));
    return tr.t("setup.summary.app", { platform: app.platform === "ios" ? "iOS" : "Android", name, where });
  }
  const browser = browserSummary(env.browser, env.browser_options, tr);
  return [env.base_url ?? "", env.device ?? "", browser].filter(Boolean).join(" · ");
}
