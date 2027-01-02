import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { EnvironmentDetails } from "../components/EnvironmentDetails";
import { collapseText, expandText } from "../lib/expandText";
import { EnvironmentFiles } from "../components/StepFiles";
import { EnvironmentVariables } from "../components/EnvironmentVariables";
import { Field, RequiredNote } from "../components/Field";
import { Icon } from "../components/Icon";
import { TargetIcon } from "../components/TargetIcon";
import { ApiError, api, post, remove } from "../lib/api";
import { EMPTY_ENV, envToForm, environmentBody, environmentVariables, validateEnvironment, type EnvForm } from "../lib/environmentForm";
import { BROWSER_CHOICES, browserChoiceLabel, browserOptionsBody, type BrowserOptionsForm } from "../lib/browserOptionsForm";
import { EN, useI18n, type Translator } from "../lib/i18n";
import type { Environment } from "../lib/types";

export { validateEnvironment };

const PANEL_MOTION_MS = 300;

function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export const deletePrompt = (name: string, tr: Translator = EN) => tr.t("setup.env.deletePrompt", { name });

export function EnvironmentsScreen() {
  const i18n = useI18n();
  const { t } = i18n;
  const client = useQueryClient();
  const envs = useQuery({ queryKey: ["environments"], queryFn: () => api<{ environments: Environment[] }>("/api/environments") });
  const devices = useQuery({ queryKey: ["devices"], queryFn: () => api<{ devices: string[] }>("/api/devices"), staleTime: Infinity });
  const [form, setForm] = useState<EnvForm>(EMPTY_ENV);
  const [editing, setEditing] = useState<string | null>(null);
  const [opened, setOpened] = useState(0);
  const [touched, setTouched] = useState(false);
  const [mode, setMode] = useState<"list" | "view" | "edit">("list");
  const [leaving, setLeaving] = useState(false);
  const leaveTimer = useRef<number | undefined>(undefined);
  const lastViewed = useRef<Environment | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(leaveTimer.current), []);
  const errors = validateEnvironment(form, i18n);
  const save = useMutation({
    mutationFn: (overwrite: boolean) => post<Environment>("/api/environments", environmentBody(form, overwrite)),
    onSuccess: (env) => {
      void client.invalidateQueries({ queryKey: ["environments"] });
      setEditing(env.name);
      setTouched(false);
    },
  });
  // A save's outcome (a 409 "Replace it" in particular) belongs to the form it was made for:
  // editing the form or opening another environment drops it, so "Replace it" can never
  // overwrite with values the conflict was not about.
  const drop = useMutation({
    mutationFn: (name: string) => remove<{ name: string; removed: boolean }>(`/api/environments/${encodeURIComponent(name)}`),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["environments"] });
      closePanel();
    },
  });
  const resetSave = save.reset;
  useEffect(() => resetSave(), [form, resetSave]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate(editing === form.name);
  };
  const shown = touched ? errors : {};
  const saveError = save.error instanceof ApiError ? save.error : null;
  const list = envs.data?.environments ?? [];
  const found = mode === "view" ? list.find((env) => env.name === editing) : undefined;
  if (found) lastViewed.current = found;
  const viewed = found ?? (leaving && mode === "view" ? lastViewed.current : undefined);
  const creating = mode === "edit" || (mode === "list" && envs.isSuccess && list.length === 0);
  const saved = Boolean(editing && list.some((env) => env.name === editing));

  function closePanel() {
    window.clearTimeout(leaveTimer.current);
    setLeaving(true);
    leaveTimer.current = window.setTimeout(() => {
      setLeaving(false);
      setForm(EMPTY_ENV);
      setEditing(null);
      setMode("list");
      setTouched(false);
    }, reducedMotion() ? 0 : PANEL_MOTION_MS);
  }
  function cancelLeaving() {
    window.clearTimeout(leaveTimer.current);
    setLeaving(false);
  }
  function startNew() {
    cancelLeaving();
    setForm(EMPTY_ENV);
    setEditing(null);
    setMode("edit");
    setOpened((count) => count + 1);
    setTouched(false);
  }
  const view = (env: Environment) => {
    cancelLeaving();
    setEditing(env.name);
    setMode("view");
    drop.reset();
  };
  const edit = (env: Environment) => {
    cancelLeaving();
    setForm(envToForm(env));
    setEditing(env.name);
    setMode("edit");
    setOpened((count) => count + 1);
    setTouched(false);
  };
  const confirmDelete = (name: string) => {
    if (window.confirm(deletePrompt(name, i18n))) drop.mutate(name);
  };

  return (
    <section className="page" aria-labelledby="envs-title">
      <header className="page-head">
        <div>
          <h1 id="envs-title">{t("nav.environments")}</h1>
          <p className="page-sub">{t("setup.env.sub", { braces: "{{name}}" })}</p>
        </div>
        <button type="button" className="button" onClick={startNew}>
          <Icon name="plus" size={13} /> {t("setup.env.new")}
        </button>
      </header>
      <div className={`split${(viewed || creating) && !leaving ? "" : " split-solo"}`}>
        <div className="panel">
          {list.length === 0 ? (
            <p className="empty-note">{t("setup.env.empty")}</p>
          ) : (
            <div className="table-wrap">
              <table className="table env-table">
                <thead>
                  <tr>
                    <th scope="col" className="env-col-name">{t("setup.env.name")}</th>
                    <th scope="col" className="env-col-where">{t("setup.env.where")}</th>
                    <th scope="col">{t("setup.env.variables")}</th>
                    <th scope="col" className="env-col-actions">
                      <span className="visually-hidden">{t("setup.env.edit")}</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {list.map((env) => (
                    <tr key={env.name} className={`row-clickable${env.name === editing ? " row-selected" : ""}`} onClick={() => view(env)}>
                      <td className="mono env-cell-name">
                        <span className="env-name">
                          <TargetIcon env={env} />
                          <button type="button" className="link-button mono" onClick={() => view(env)} aria-label={t("setup.env.view", { name: env.name })}>
                            {env.name}
                          </button>
                        </span>
                      </td>
                      <td className="mono" onPointerEnter={(event) => expandText(event.currentTarget, ".env-where")} onPointerLeave={(event) => collapseText(event.currentTarget, ".env-where")}>
                        <span className="env-where" title={whereOf(env) ?? undefined}>
                          {whereOf(env) ?? <span className="muted">{t("setup.env.none")}</span>}
                        </span>
                      </td>
                      <td>
                        <span className="env-vars">
                          {environmentVariables(env).length ? (
                            environmentVariables(env).map((row) => (
                              <span key={row.key} className="tag mono" title={row.secret ? t("setup.env.secretTitle", { name: row.value }) : undefined}>
                                {row.secret ? <Icon name="key" size={11} /> : null} {row.key}
                              </span>
                            ))
                          ) : (
                            <span className="muted">{t("setup.env.none")}</span>
                          )}
                        </span>
                      </td>
                      <td className="nowrap" onClick={(event) => event.stopPropagation()}>
                        {env.desktop ? null : (
                          <button type="button" className="button button-small button-ghost" onClick={() => edit(env)}>
                            {t("setup.env.edit")}
                          </button>
                        )}
                        <button
                          type="button"
                          className="button button-small button-ghost button-danger-text"
                          onClick={() => confirmDelete(env.name)}
                          aria-label={t("setup.env.deleteLabel", { name: env.name })}
                          disabled={drop.isPending}
                        >
                          {t("setup.env.delete")}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <div className="split-side">
          {viewed ? (
            <EnvironmentDetails
              key={viewed.name}
              env={viewed}
              onEdit={() => edit(viewed)}
              onDelete={() => confirmDelete(viewed.name)}
              onClose={closePanel}
              deleting={drop.isPending}
              error={drop.error ? (drop.error as Error).message : null}
            />
          ) : creating ? (
            <form className="panel form" onSubmit={submit} noValidate aria-labelledby="env-form-title">
              <h2 id="env-form-title">{editing ? t("setup.env.editTitle", { name: editing }) : t("setup.env.new")}</h2>
              <RequiredNote />
              <Field id="env-name" label={t("setup.env.name")} error={shown.name} required>
                <input className="mono" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="staging" />
              </Field>
              <Field id="env-target" label={t("setup.env.target")}>
                <select value={form.target} onChange={(event) => setForm({ ...form, target: event.target.value as EnvForm["target"] })}>
                  <option value="web">{t("setup.env.targetWeb")}</option>
                  <option value="app">{t("setup.env.targetApp")}</option>
                </select>
              </Field>
              <Field
                id="env-base-url"
                label={t("start.baseUrl")}
                error={shown.baseUrl}
                required={form.target === "web"}
                help={form.target === "app" ? t("setup.env.baseUrlAppHelp") : undefined}
              >
                <input className="mono" value={form.baseUrl} onChange={(event) => setForm({ ...form, baseUrl: event.target.value })} placeholder="http://localhost:3000" />
              </Field>
              {form.target === "web" ? (
                <>
                  <Field id="env-device" label={t("setup.env.device")} help={t("setup.env.deviceHelp")}>
                    <select value={form.device} onChange={(event) => setForm({ ...form, device: event.target.value })}>
                      <option value="">{t("setup.env.deviceNone")}</option>
                      {deviceChoices(devices.data?.devices ?? [], form.device).map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <div className="field-row">
                    <Field id="env-viewport" label={t("setup.env.viewport")} error={shown.viewport} help={form.device ? t("setup.env.viewportHelp") : undefined}>
                      <input className="mono" value={form.viewport} onChange={(event) => setForm({ ...form, viewport: event.target.value })} />
                    </Field>
                    <Field id="env-browser" label={t("setup.env.browser")}>
                      <select value={form.browser} onChange={(event) => setForm({ ...form, browser: event.target.value })}>
                        {BROWSER_CHOICES.map((choice) => (
                          <option key={choice.value} value={choice.value}>
                            {browserChoiceLabel(choice.value, i18n)}
                          </option>
                        ))}
                      </select>
                    </Field>
                  </div>
                  <BrowserOptionsFields form={form} setForm={setForm} errors={shown} />
                </>
              ) : (
                <AppFields form={form} setForm={setForm} errors={shown} />
              )}
              <EnvironmentVariables rows={form.variables} errors={shown} onChange={(variables) => setForm({ ...form, variables })} />
              <EnvironmentFiles key={opened} environment={editing || null} />
              {saveError ? (
                <p className="callout callout-fail" role="alert">
                  {saveError.message}
                  {saveError.status === 409 ? (
                    <button type="button" className="link-button" onClick={() => save.mutate(true)}>
                      {t("setup.env.replace")}
                    </button>
                  ) : null}
                </p>
              ) : null}
              {save.isSuccess && !touched ? <p className="notice" role="status">{t("setup.env.saved", { path: `.hercules/envs/${form.name}.json` })}</p> : null}
              <footer className="form-actions">
                <button type="submit" className="button button-primary" disabled={save.isPending}>
                  <Icon name="save" size={14} /> {t("setup.env.save")}
                </button>
                {saved ? (
                  <button type="button" className="button" onClick={() => setMode("view")}>
                    {t("setup.env.closeEditor")}
                  </button>
                ) : list.length ? (
                  <button type="button" className="button button-ghost" onClick={closePanel}>
                    {t("common.cancel")}
                  </button>
                ) : null}
              </footer>
            </form>
          ) : null}
        </div>
      </div>
    </section>
  );
}

/** The device names to offer: the known ones, plus the environment's own device when it is not among them. */
export function deviceChoices(known: string[], current: string): string[] {
  return current && !known.includes(current) ? [current, ...known] : known;
}

export function whereOf(env: Environment): string | null {
  const app = env.mobile;
  if (env.desktop) return env.desktop.profile;
  if (!app) return env.base_url ?? null;
  const file = app.app?.trim();
  if (file) return /^[a-z][a-z0-9+.-]*:\/\//i.test(file) ? file : file.split(/[\\/]/).pop() || file;
  return (app.platform === "ios" ? app.bundle_id : app.package) ?? null;
}

function BrowserOptionsFields({ form, setForm, errors }: { form: EnvForm; setForm: (form: EnvForm) => void; errors: Record<string, string> }) {
  const { t } = useI18n();
  const options = form.browserOptions;
  const update = (change: Partial<BrowserOptionsForm>) => setForm({ ...form, browserOptions: { ...options, ...change } });
  const count = Object.keys(browserOptionsBody(options) ?? {}).length;
  return (
    <details className="advanced env-browser-options" open={count > 0}>
      <summary>
        {t("setup.env.bo")}
        {count ? t("setup.env.boSet", { count }) : ""}
        <span className="muted">{t("setup.env.boAbout")}</span>
      </summary>
      <div className="field-row">
        <Field id="env-bo-locale" label={t("setup.env.locale")} error={errors["bo.locale"]}>
          <input className="mono" value={options.locale} onChange={(event) => update({ locale: event.target.value })} placeholder="en-GB" />
        </Field>
        <Field id="env-bo-timezone" label={t("setup.env.timezone")} error={errors["bo.timezoneId"]}>
          <input className="mono" value={options.timezoneId} onChange={(event) => update({ timezoneId: event.target.value })} placeholder="Europe/Berlin" />
        </Field>
        <Field id="env-bo-color" label={t("setup.env.color")}>
          <select value={options.colorScheme} onChange={(event) => update({ colorScheme: event.target.value as BrowserOptionsForm["colorScheme"] })}>
            <option value="">{t("setup.env.colorDefault")}</option>
            <option value="light">{t("setup.env.colorLight")}</option>
            <option value="dark">{t("setup.env.colorDark")}</option>
            <option value="no-preference">{t("setup.env.colorNone")}</option>
          </select>
        </Field>
      </div>
      <Field
        id="env-bo-state"
        label={t("setup.env.state")}
        error={errors["bo.storageState"]}
        help={t("setup.env.stateHelp")}
      >
        <input className="mono" value={options.storageState} onChange={(event) => update({ storageState: event.target.value })} placeholder=".hercules/auth/admin.json" />
      </Field>
      <Field id="env-bo-ua" label={t("setup.env.ua")}>
        <input className="mono" value={options.userAgent} onChange={(event) => update({ userAgent: event.target.value })} placeholder={t("setup.env.uaPlaceholder")} />
      </Field>
      <Field id="env-bo-args" label={t("setup.env.args")} error={errors["bo.args"]} help={t("setup.env.argsHelp")}>
        <input className="mono" value={options.args} onChange={(event) => update({ args: event.target.value })} placeholder="--lang=de --disable-gpu" />
      </Field>
      <div className="field-row env-checks">
        <label className="field-check">
          <input type="checkbox" checked={options.ignoreHttpsErrors} onChange={(event) => update({ ignoreHttpsErrors: event.target.checked })} /> {t("setup.env.https")}
        </label>
        <label className="field-check">
          <input type="checkbox" checked={options.headed} onChange={(event) => update({ headed: event.target.checked })} /> {t("setup.env.headed")}
        </label>
        <label className="field-check">
          <input type="checkbox" checked={options.recordVideo} onChange={(event) => update({ recordVideo: event.target.checked })} /> {t("setup.env.video")}
        </label>
      </div>
      <Field
        id="env-bo-more"
        label={t("setup.env.more")}
        error={errors["bo.more"]}
        help={t("setup.env.moreHelp", {
          example: '{"geolocation": {"latitude": 52.52, "longitude": 13.4}, "permissions": ["geolocation"], "extra_http_headers": {"Authorization": {"secret": "API_TOKEN"}}, "context_extra": {"strict_selectors": true}}',
          secret: '{"secret": "ENV_VAR"}',
        })}
      >
        <textarea className="mono" rows={5} value={options.more} onChange={(event) => update({ more: event.target.value })} placeholder="{}" />
      </Field>
    </details>
  );
}

function AppFields({ form, setForm, errors }: { form: EnvForm; setForm: (form: EnvForm) => void; errors: Record<string, string> }) {
  const { t } = useI18n();
  const android = form.platform === "android";
  return (
    <>
      <div className="field-row">
        <Field id="env-platform" label={t("setup.env.platform")}>
          <select value={form.platform} onChange={(event) => setForm({ ...form, platform: event.target.value as EnvForm["platform"] })}>
            <option value="android">Android (UiAutomator2)</option>
            <option value="ios">iOS (XCUITest)</option>
          </select>
        </Field>
        <Field id="env-cloud" label={t("setup.env.runsOn")} error={errors.cloud}>
          <select value={form.cloud} onChange={(event) => setForm({ ...form, cloud: event.target.value as EnvForm["cloud"] })}>
            <option value="">{t("setup.env.localAppium")}</option>
            <option value="browserstack">BrowserStack</option>
            <option value="saucelabs">Sauce Labs</option>
          </select>
        </Field>
      </div>
      <Field id="env-app" label={t("setup.env.app")} error={errors.app} required={Boolean(form.cloud)} help={form.cloud ? t("setup.env.appCloudHelp") : t("setup.env.appHelp")}>
        <input className="mono" value={form.app} onChange={(event) => setForm({ ...form, app: event.target.value })} placeholder={android ? "apps/demo.apk" : "apps/Demo.app"} />
      </Field>
      {android ? (
        <div className="field-row">
          <Field id="env-package" label={t("setup.env.package")} error={errors.appPackage}>
            <input className="mono" value={form.appPackage} onChange={(event) => setForm({ ...form, appPackage: event.target.value })} placeholder="com.android.settings" />
          </Field>
          <Field id="env-activity" label={t("setup.env.activity")} error={errors.activity}>
            <input className="mono" value={form.activity} onChange={(event) => setForm({ ...form, activity: event.target.value })} placeholder=".Settings" />
          </Field>
        </div>
      ) : (
        <Field id="env-bundle-id" label={t("setup.env.bundleId")} error={errors.bundleId}>
          <input className="mono" value={form.bundleId} onChange={(event) => setForm({ ...form, bundleId: event.target.value })} placeholder="com.apple.Preferences" />
        </Field>
      )}
      <div className="field-row">
        <Field id="env-app-device" label={t("setup.env.appDevice")}>
          <input className="mono" value={form.appDevice} onChange={(event) => setForm({ ...form, appDevice: event.target.value })} placeholder={android ? "emulator-5554" : "iPhone 15"} />
        </Field>
        <Field id="env-platform-version" label={t("setup.env.osVersion")} error={errors.platformVersion}>
          <input className="mono" value={form.platformVersion} onChange={(event) => setForm({ ...form, platformVersion: event.target.value })} placeholder={android ? "14" : "17.5"} />
        </Field>
      </div>
      {form.cloud ? (
        <p className="field-help">{t("setup.env.cloudCreds", { cloud: form.cloud === "browserstack" ? "BrowserStack" : "Sauce Labs", path: `mobile.${form.cloud}` })}</p>
      ) : (
        <Field id="env-appium-url" label={t("setup.env.appium")} error={errors.appiumUrl} help={t("setup.env.appiumHelp", { url: "http://127.0.0.1:4723" })}>
          <input className="mono" value={form.appiumUrl} onChange={(event) => setForm({ ...form, appiumUrl: event.target.value })} placeholder="http://127.0.0.1:4723" />
        </Field>
      )}
    </>
  );
}
