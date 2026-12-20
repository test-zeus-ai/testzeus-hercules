import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "wouter";
import { api, post } from "../lib/api";
import {
  EMPTY_CLOUD_RUN_FORM,
  browserLabel,
  cloudHasOsChoice,
  RECOMMENDED_CLOUD,
  cloudBundleUrl,
  cloudRunBlocker,
  cloudRunBody,
  connectionLabel,
  defaultCloud,
  osLabel,
  validateCloudRunForm,
  type CloudKind,
  type CloudRunForm,
} from "../lib/clouds";
import { isCloudRun, isCloudsReport } from "../lib/guards";
import { useI18n, rich } from "../lib/i18n";
import type { CloudId, CloudRun, CloudsReport } from "../lib/types";
import { CloudMark } from "./CloudCard";
import { Field } from "./Field";
import { Icon } from "./Icon";
import { Modal } from "./Modal";

/** A translated sentence with React nodes in its {placeholders} (code, names). */
/**
 * "Run on a cloud" for a passed run: pick a connected cloud and a browser and OS (web) or a
 * device (native app), start the exported test there, or download it as a project for the cloud's CI.
 */
export function RunOnCloudDialog({ runId, native = false, onClose, onStarted }: { runId: string; native?: boolean; onClose: () => void; onStarted: (run: CloudRun) => void }) {
  const i18n = useI18n();
  const { t } = i18n;
  const kind: CloudKind = native ? "mobile" : "web";
  const report = useQuery({ queryKey: ["clouds"], queryFn: () => api<CloudsReport>("/api/clouds", { guard: isCloudsReport }) });
  const data = report.data;
  const [picked, setPicked] = useState<CloudId | null>(null);
  const [form, setForm] = useState<CloudRunForm>(EMPTY_CLOUD_RUN_FORM);
  const start = useMutation({
    mutationFn: (cloud: CloudId) => post<CloudRun>(`/api/runs/${encodeURIComponent(runId)}/cloud-runs`, cloudRunBody(cloud, form, kind), isCloudRun),
    onSuccess: onStarted,
  });

  const cloudId = picked ?? (data ? defaultCloud(data.clouds, kind, data.egress_allows) : null);
  const cloud = data?.clouds.find((item) => item.id === cloudId) ?? null;
  const blocker = cloud && data ? cloudRunBlocker(cloud, kind, data.egress_allows, i18n) : null;
  const errors = validateCloudRunForm(form, kind, i18n);
  const valid = Object.keys(errors).length === 0;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (cloud && !blocker && valid) start.mutate(cloud.id);
  };

  return (
    <Modal title={t("setup.runs.runOnCloud")} onClose={onClose} wide>
      <form className="cloud-run-dialog" onSubmit={submit} noValidate>
        <p className="muted small">{native ? t("setup.roc.introDevices") : t("setup.roc.introBrowsers")}</p>
        {report.isError ? (
          <p className="callout callout-fail" role="alert">
            {t("setup.int.readError", { message: (report.error as Error).message })}
          </p>
        ) : null}
        {!data && !report.isError ? <p className="muted">{t("setup.roc.loading")}</p> : null}
        {data && !data.egress_allows ? (
          <p className="callout callout-warn">
            <Icon name="alert" size={13} /> {t("setup.roc.local")}
          </p>
        ) : null}
        {data ? (
          <fieldset className="cloud-picker">
            <legend className="field-label">{t("setup.roc.cloud")}</legend>
            {data.clouds.map((item) => {
              const reason = cloudRunBlocker(item, kind, data.egress_allows, i18n);
              const reasonId = `pick-${item.id}-reason`;
              return (
                <label key={item.id} className={`cloud-option${item.id === cloudId ? " cloud-option-on" : ""}${reason ? " cloud-option-blocked" : ""}`}>
                  <input type="radio" name="cloud" value={item.id} checked={item.id === cloudId} onChange={() => setPicked(item.id)} aria-describedby={reasonId} />
                  <CloudMark cloud={item.id} name={item.name} small />
                  <span className="cloud-option-body">
                    <span className="cloud-option-name">
                      {item.name}
                      {item.id === RECOMMENDED_CLOUD ? <span className="tag tag-recommended">{t("setup.roc.free")}</span> : null}
                    </span>
                    <span id={reasonId} className={`small ${reason ? "cloud-option-reason" : "muted"}`}>
                      {reason ?? connectionLabel(item, i18n)}
                    </span>
                  </span>
                  {reason ? <span className="tag">{t("setup.roc.cantRun")}</span> : <span className="tag tag-check-ok">{t("setup.card.ready")}</span>}
                </label>
              );
            })}
            {data.clouds.some((item) => !item.connected) ? (
              <p className="small cloud-picker-hint">
                <Link href="/integrations">{t("setup.roc.connect")}</Link>
              </p>
            ) : null}
          </fieldset>
        ) : null}

        {data ? (
          native ? (
            <div className="field-row">
              <Field id="cloud-run-device" label={t("setup.dev.device")} error={errors.device} help={t("setup.roc.deviceHelp")}>
                <input className="mono" value={form.device} onChange={(event) => setForm({ ...form, device: event.target.value })} placeholder="Google Pixel 8" />
              </Field>
              <Field id="cloud-run-version" label={t("setup.env.osVersion")} error={errors.platformVersion} help={t("setup.roc.versionHelp")}>
                <input className="mono" value={form.platformVersion} onChange={(event) => setForm({ ...form, platformVersion: event.target.value })} placeholder="14" />
              </Field>
            </div>
          ) : (
            <div className="field-row">
              <Field id="cloud-run-browser" label={t("setup.dev.browser")}>
                <select value={form.browser} onChange={(event) => setForm({ ...form, browser: event.target.value })}>
                  <option value="">{t("setup.roc.runBrowser")}</option>
                  {data.browsers.filter((browser) => !(cloud?.self_hosted && browser === "edge")).map((browser) => (
                    <option key={browser} value={browser}>
                      {browserLabel(browser)}
                    </option>
                  ))}
                </select>
              </Field>
              {cloud && !cloudHasOsChoice(cloud) ? null : (
                <Field id="cloud-run-os" label={t("setup.dev.osFull")}>
                  <select value={form.os} onChange={(event) => setForm({ ...form, os: event.target.value })}>
                    {data.os_names.map((name) => (
                      <option key={name} value={name}>
                        {osLabel(name)}
                      </option>
                    ))}
                  </select>
                </Field>
              )}
            </div>
          )
        ) : null}

        {start.error ? (
          <p className="callout callout-fail" role="alert">
            {(start.error as Error).message}
          </p>
        ) : null}

        {cloud ? (
          <footer className="cloud-run-actions">
            <a className="button" href={valid ? cloudBundleUrl(runId, cloud.id, form, kind) : undefined} aria-disabled={!valid || undefined} download title={t("setup.roc.bundleTitle", { config: cloud.ci_config, runner: cloud.ci_runner })}>
              <Icon name="save" size={13} /> {t("setup.roc.download", { cloud: cloud.name })}
            </a>
            <button type="submit" className="button button-primary" disabled={Boolean(blocker) || !valid || start.isPending} aria-describedby={blocker ? `pick-${cloud.id}-reason` : undefined}>
              <Icon name="cloud" size={14} /> {start.isPending ? t("start.starting") : t("setup.roc.runOn", { cloud: cloud.name })}
            </button>
          </footer>
        ) : null}
        {cloud ? (
          <p className="muted small">
            {rich(t("setup.roc.includes"), {
              config: <span className="mono">{cloud.ci_config}</span>,
              runner: <span className="mono">{cloud.ci_runner}</span>,
              user: <span className="mono">{cloud.username_env}</span>,
              key: <span className="mono">{cloud.access_key_env}</span>,
              farm: cloud.self_hosted ? t("setup.roc.farmNote") : "",
            })}
          </p>
        ) : null}
      </form>
    </Modal>
  );
}
