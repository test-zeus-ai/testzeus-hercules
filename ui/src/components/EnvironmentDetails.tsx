import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { api } from "../lib/api";
import { browserChoiceLabel } from "../lib/browserOptionsForm";
import { environmentVariables, secretVariables } from "../lib/environmentForm";
import { useI18n, type MessageKey } from "../lib/i18n";
import type { Environment, SecretSource, SecretStatus, StepFiles } from "../lib/types";
import { Icon } from "./Icon";
import { fileSize } from "./StepFiles";

const SOURCE_LABEL: Record<SecretSource, MessageKey> = { env: "setup.env.source.env", file: "setup.env.source.file", none: "setup.env.source.none" };

function shown(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value);
}

export function EnvironmentDetails({
  env,
  onEdit,
  onDelete,
  onClose,
  deleting,
  error,
}: {
  env: Environment;
  onEdit: () => void;
  onDelete: () => void;
  onClose?: () => void;
  deleting: boolean;
  error: string | null;
}) {
  const i18n = useI18n();
  const { t } = i18n;
  const variables = environmentVariables(env);
  const secrets = secretVariables(variables);
  const status = useQuery({
    queryKey: ["secrets", secrets.join(",")],
    queryFn: () => api<{ secrets: SecretStatus[]; file: string }>(`/api/secrets?names=${encodeURIComponent(secrets.join(","))}`),
    enabled: secrets.length > 0,
  });
  const sources = new Map((status.data?.secrets ?? []).map((item) => [item.name, item.source]));
  const files = useQuery({ queryKey: ["environment-files", env.name], queryFn: () => api<StepFiles>(`/api/environments/${encodeURIComponent(env.name)}/files`) });
  const app = env.mobile;
  // [label key, value]; the target, cloud and browser are words, the rest are names and shown in monospace.
  const rows: [MessageKey, ReactNode][] = env.desktop
    ? [["setup.env.target", t("setup.target.desktop")]]
    : app
    ? [
        ["setup.env.target", t("setup.env.nativeApp", { platform: app.platform === "ios" ? "iOS" : "Android" })],
        ["setup.env.runsOn", app.cloud === "browserstack" ? "BrowserStack" : app.cloud === "saucelabs" ? "Sauce Labs" : t("setup.env.localAppium")],
        ["setup.env.app", app.app],
        ["setup.env.package", app.package],
        ["setup.env.activity", app.activity],
        ["setup.env.bundleId", app.bundle_id],
        ["setup.env.appDevice", app.device],
        ["setup.env.osVersion", app.platform_version],
        ["setup.env.appium", app.cloud ? null : app.appium_url],
        ["start.baseUrl", env.base_url],
      ]
    : [
        ["setup.env.target", t("setup.env.targetWeb")],
        ["start.baseUrl", env.base_url],
        ["setup.env.device", env.device],
        ["setup.env.viewport", env.viewport],
        ["setup.env.browser", browserChoiceLabel(env.browser ?? "", i18n)],
      ];
  const words = new Set<MessageKey>(["setup.env.target", "setup.env.runsOn", "setup.env.browser"]);
  const options = Object.entries(env.browser_options ?? {});
  return (
    <section className="panel env-details" aria-labelledby="env-details-title">
      <div className="panel-head">
        <h2 id="env-details-title" className="mono">
          {env.name}
        </h2>
        <div className="editor-actions">
          {env.desktop ? null : (
            <button type="button" className="button button-small" onClick={onEdit}>
              {t("setup.env.editEnv")}
            </button>
          )}
          <button type="button" className="button button-small button-danger" onClick={onDelete} disabled={deleting}>
            {t("setup.env.deleteEnv")}
          </button>
          {onClose ? (
            <button type="button" className="icon-button" onClick={onClose} aria-label={t("common.close")} title={t("common.close")}>
              <Icon name="cross" size={14} />
            </button>
          ) : null}
        </div>
      </div>
      {env.desktop ? <p className="muted">{t("setup.env.desktopAbout")}</p> : null}
      {error ? (
        <p className="callout callout-fail" role="alert">
          {error}
        </p>
      ) : null}
      <dl className="kv">
        {rows
          .filter(([, value]) => value !== null && value !== undefined && value !== "")
          .map(([label, value]) => (
            <div key={label} className="kv-row">
              <dt>{t(label)}</dt>
              <dd className={words.has(label) ? undefined : "mono"}>{value}</dd>
            </div>
          ))}
        {options.length ? (
          <div className="kv-row">
            <dt>{t("setup.env.bo")}</dt>
            <dd>
              <ul className="plain-list mono">
                {options.map(([key, value]) => (
                  <li key={key}>
                    {key}: {shown(value)}
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        ) : null}
      </dl>

      <h3>{t("setup.env.varsSecrets")}</h3>
      {variables.length ? (
        <dl className="kv">
          {variables.map((row) => (
            <div key={row.key} className="kv-row">
              <dt className="mono">{`{{${row.key}}}`}</dt>
              <dd className="mono">
                {row.secret ? (
                  <span className={`tag secret-source secret-source-${sources.get(row.value) ?? "none"}`}>
                    <Icon name="key" size={11} /> {row.value}
                    {sources.get(row.value) ? `: ${t(SOURCE_LABEL[sources.get(row.value)!])}` : ""}
                  </span>
                ) : (
                  row.value
                )}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="muted small">{t("setup.env.noneDot")}</p>
      )}

      <h3>{t("setup.env.files")}</h3>
      {files.data?.files.length ? (
        <ul className="env-file-list">
          {files.data.files.map((file) => (
            <li key={file.name}>
              <span className="mono">{file.name}</span>
              <span className="muted small">{fileSize(file.size)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">{t("setup.env.noneDot")}</p>
      )}
    </section>
  );
}
