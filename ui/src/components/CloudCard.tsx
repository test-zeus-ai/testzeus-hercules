import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { post, put, remove } from "../lib/api";
import { RECOMMENDED_CLOUD, cloudMonogram, connectionLabel } from "../lib/clouds";
import { useI18n, rich } from "../lib/i18n";
import type { Cloud, CloudCheck, CloudRegionSaved, CloudRemoved, CloudSaved } from "../lib/types";
import { CloudDevicesDialog, CloudDevicesSummary, devicesKey, useCloudDevices } from "./CloudDevices";
import { CloudLogo } from "./CloudLogo";
import { Field } from "./Field";
import { Icon } from "./Icon";

/** A translated sentence with React nodes in its {placeholders} (code, names). */
/** A cloud's logo on a square tile; its monogram when Hercules has no logo for it. Decorative: the name is shown beside it. */
export function CloudMark({ cloud, name, small = false }: { cloud: string; name: string; small?: boolean }) {
  const logo = CloudLogo({ cloud });
  return (
    <span className={`cloud-mark${logo ? " cloud-mark-logo" : ""}${small ? " cloud-mark-small" : ""}`} aria-hidden="true">
      {logo ?? cloudMonogram(name)}
    </span>
  );
}

type Outcome = { tone: "ok" | "fail" | "note"; text: string };

function Readiness({ label, reason }: { label: string; reason: string | null }) {
  const { t } = useI18n();
  return (
    <div className={`cloud-ready-item${reason ? " cloud-ready-no" : ""}`}>
      <dt>{label}</dt>
      <dd>
        {reason ? (
          <>
            <span className="text-fail">
              <Icon name="cross" size={12} /> {t("setup.card.notReady")}
            </span>
            <span className="cloud-ready-reason">{reason}</span>
          </>
        ) : (
          <span className="text-pass">
            <Icon name="check" size={12} /> {t("setup.card.ready")}
          </span>
        )}
      </dd>
    </div>
  );
}

function ConnectForm({ cloud, onOutcome }: { cloud: Cloud; onOutcome: (outcomes: Outcome[]) => void }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const [username, setUsername] = useState("");
  const [accessKey, setAccessKey] = useState("");
  const [pool, setPool] = useState("");
  const [touched, setTouched] = useState(false);
  const farm = cloud.self_hosted;
  const save = useMutation({
    mutationFn: () => put<CloudSaved>(`/api/clouds/${cloud.id}`, { username: username.trim(), access_key: accessKey, ...(farm && pool.trim() ? { region: pool.trim() } : {}) }),
    onSuccess: (saved) => {
      // The key goes to the daemon once and is never kept in the page.
      setAccessKey("");
      setUsername("");
      setPool("");
      setTouched(false);
      onOutcome([{ tone: saved.check.ok ? "ok" : "fail", text: saved.check.ok ? t("setup.card.saved", { message: saved.check.message }) : t("setup.card.savedFailed", { message: saved.check.message }) }, ...(saved.note ? [{ tone: "note" as const, text: saved.note }] : [])]);
      void client.invalidateQueries({ queryKey: ["clouds"] });
    },
  });
  const secret = cloud.secret_label;
  const errors = {
    username: username.trim() ? (farm && !/^https?:\/\/[^\s/]+/i.test(username.trim()) ? t("setup.card.errScheme") : undefined) : farm ? t("setup.card.errFarm") : t("setup.card.errUser"),
    accessKey: accessKey ? undefined : t("setup.card.errKey", { secret }),
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setTouched(true);
    if (!errors.username && !errors.accessKey) save.mutate();
  };
  return (
    <form className="form cloud-form" onSubmit={submit} noValidate aria-label={t("setup.card.connectLabel", { cloud: cloud.name })}>
      <div className="field-row">
        <Field id={`cloud-${cloud.id}-username`} label={farm ? t("setup.card.farmUrl") : t("setup.card.user")} error={touched ? errors.username : undefined} help={farm ? t("setup.card.farmHelp") : undefined} required>
          <input className="mono" value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="off" spellCheck={false} autoCapitalize="off" placeholder={cloud.username ?? (farm ? "https://hearth.example.com" : "")} />
        </Field>
        <Field id={`cloud-${cloud.id}-key`} label={farm ? t("setup.card.key") : t("setup.card.accessKey")} error={touched ? errors.accessKey : undefined} required>
          <input className="mono" type="password" value={accessKey} onChange={(event) => setAccessKey(event.target.value)} autoComplete="off" spellCheck={false} autoCapitalize="off" />
        </Field>
      </div>
      {farm ? (
        <Field id={`cloud-${cloud.id}-pool`} label={t("setup.card.pool")} help={t("setup.card.poolHelp")}>
          <input className="mono" value={pool} onChange={(event) => setPool(event.target.value)} autoComplete="off" spellCheck={false} autoCapitalize="off" placeholder={cloud.region ?? ""} />
        </Field>
      ) : null}
      <p className="cloud-form-links small">
        <a href={cloud.keys_url} target="_blank" rel="noopener noreferrer">
          {farm ? t("setup.card.whereKeyFarm") : t("setup.card.whereKey")} <Icon name="link" size={12} />
        </a>
        <a href={cloud.signup_url} target="_blank" rel="noopener noreferrer">
          {farm ? t("setup.card.noFarm") : t("setup.card.signup")} <Icon name="link" size={12} />
        </a>
      </p>
      {save.error ? (
        <p className="callout callout-fail" role="alert">
          {(save.error as Error).message}
        </p>
      ) : null}
      <footer className="form-actions">
        <button type="submit" className="button button-primary" disabled={save.isPending}>
          <Icon name="plug" size={14} /> {save.isPending ? t("setup.card.connecting") : cloud.connected ? t("setup.card.saveKeys") : t("setup.card.connectLabel", { cloud: cloud.name })}
        </button>
      </footer>
    </form>
  );
}

function RegionPicker({ cloud, onOutcome }: { cloud: Cloud; onOutcome: (outcomes: Outcome[]) => void }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (region: string) => put<CloudRegionSaved>(`/api/clouds/${cloud.id}/region`, { region }),
    onSuccess: (saved) => {
      const checked: Outcome[] = saved.check ? [{ tone: saved.check.ok ? "ok" : "fail", text: saved.check.ok ? t("setup.card.regionSaved", { region: saved.region ?? "", message: saved.check.message }) : t("setup.card.regionFailed", { message: saved.check.message }) }] : [{ tone: "note", text: t("setup.card.regionOnly", { region: saved.region ?? "" }) }];
      onOutcome([...checked, ...(saved.note ? [{ tone: "note" as const, text: saved.note }] : [])]);
      void client.invalidateQueries({ queryKey: ["clouds"] });
    },
    onError: (error) => onOutcome([{ tone: "fail", text: (error as Error).message }]),
  });
  const fromEnv = cloud.region_source === "env";
  return (
    <div className="cloud-region">
      <Field id={`cloud-${cloud.id}-region`} label={t("setup.card.region")} help={
          fromEnv ? (
            <>{rich(t("setup.card.regionEnv"), { env: <code>{cloud.region_env}</code> })}</>
          ) : cloud.id === "testmu" ? (
            t("setup.card.regionTestmu")
          ) : (
            t("setup.card.regionDefault")
          )
        }>
        <select className="mono" value={cloud.region ?? ""} onChange={(event) => save.mutate(event.target.value)} disabled={fromEnv || save.isPending}>
          {cloud.regions.map((region) => (
            <option key={region} value={region}>
              {region}
            </option>
          ))}
        </select>
      </Field>
    </div>
  );
}

/** One test cloud on the Integrations screen: status, what it can run here, connect, check, list devices, disconnect. */
export function CloudCard({ cloud }: { cloud: Cloud }) {
  const i18n = useI18n();
  const { t } = i18n;
  const client = useQueryClient();
  const [outcomes, setOutcomes] = useState<Outcome[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [showDevices, setShowDevices] = useState(false);
  const devices = useCloudDevices(cloud);
  useEffect(() => {
    // Disconnecting forgets the saved list on the daemon; forget it here too.
    if (!cloud.connected) {
      client.removeQueries({ queryKey: devicesKey(cloud) });
      setShowDevices(false);
    }
  }, [client, cloud]);
  const fetchDevices = () =>
    devices.refresh.mutate(undefined, {
      onSuccess: () => {
        setOutcomes([]);
        setShowDevices(true);
      },
      onError: (error) => setOutcomes([{ tone: "fail", text: t("setup.card.fetchFailed", { message: (error as Error).message }) }]),
    });
  const check = useMutation({
    mutationFn: () => post<CloudCheck>(`/api/clouds/${cloud.id}/check`),
    onSuccess: (result) => setOutcomes([{ tone: result.ok ? "ok" : "fail", text: result.message }]),
    onError: (error) => setOutcomes([{ tone: "fail", text: (error as Error).message }]),
  });
  const disconnect = useMutation({
    mutationFn: () => remove<CloudRemoved>(`/api/clouds/${cloud.id}`),
    onSuccess: (result) => {
      setConfirming(false);
      setOutcomes([{ tone: "note", text: result.removed ? t("setup.card.keysRemoved") : t("setup.card.noKeys") }, ...(result.note ? [{ tone: "note" as const, text: result.note }] : [])]);
      void client.invalidateQueries({ queryKey: ["clouds"] });
    },
    onError: (error) => {
      setConfirming(false);
      setOutcomes([{ tone: "fail", text: (error as Error).message }]);
    },
  });
  const fromEnv = cloud.source === "env";
  const titleId = `cloud-${cloud.id}-title`;

  return (
    <article className={`panel cloud-card${cloud.connected ? " cloud-card-on" : ""}`} aria-labelledby={titleId}>
      <header className="cloud-card-head">
        {/* The logo repeats the name's link for the mouse; keyboard and screen reader users get the name's. */}
        <a className="cloud-site" href={cloud.website_url} target="_blank" rel="noopener noreferrer" tabIndex={-1} aria-hidden="true" title={t("setup.card.website", { cloud: cloud.name })}>
          <CloudMark cloud={cloud.id} name={cloud.name} />
        </a>
        <div className="cloud-card-title">
          <h2 id={titleId}>
            <a className="cloud-site-name" href={cloud.website_url} target="_blank" rel="noopener noreferrer" title={t("setup.card.websiteNewTab", { cloud: cloud.name })}>
              {cloud.name}
            </a>
          </h2>
          {cloud.id === RECOMMENDED_CLOUD ? <span className="tag tag-recommended">{t("setup.card.recommended")}</span> : null}
          <span className={`cloud-status${cloud.connected ? " cloud-status-on" : ""}`}>
            <span className="cloud-status-dot" aria-hidden="true" />
            {connectionLabel(cloud, i18n)}
          </span>
        </div>
        <a className="button button-small button-ghost cloud-dashboard" href={cloud.dashboard_url} target="_blank" rel="noopener noreferrer" aria-label={t(cloud.self_hosted ? "setup.card.openFarmLabel" : "setup.card.openDashLabel", { cloud: cloud.name })}>
          {cloud.self_hosted ? t("setup.card.openFarm") : t("setup.card.dashboard")} <Icon name="link" size={12} />
        </a>
      </header>

      <dl className="cloud-ready">
        <Readiness label={t("setup.card.web")} reason={cloud.web_ready} />
        <Readiness label={t("setup.card.native")} reason={cloud.mobile_ready} />
      </dl>
      {cloud.regions.length ? <RegionPicker cloud={cloud} onOutcome={setOutcomes} /> : cloud.region ? <p className="small muted">{t(cloud.self_hosted ? "setup.card.poolValue" : "setup.card.regionValue", { region: cloud.region })}</p> : null}
      {cloud.problem ? (
        <p className="callout callout-warn">
          <Icon name="alert" size={13} /> {cloud.problem}
        </p>
      ) : null}

      {fromEnv ? (
        <div className="callout callout-note cloud-env">
          <span>
            {rich(t(cloud.self_hosted ? "setup.card.envFarm" : "setup.card.envKeys"), { user: <code>{cloud.username_env}</code>, key: <code>{cloud.access_key_env}</code> })}
          </span>
        </div>
      ) : cloud.connected ? (
        <details className="option-group option-details cloud-replace">
          <summary>
            <span className="option-group-title">{t("setup.card.replaceKeys")}</span>
          </summary>
          <div className="option-group-body">
            <ConnectForm cloud={cloud} onOutcome={setOutcomes} />
          </div>
        </details>
      ) : (
        <ConnectForm cloud={cloud} onOutcome={setOutcomes} />
      )}

      {cloud.connected && devices.catalog ? <CloudDevicesSummary catalog={devices.catalog} /> : null}

      <div className="cloud-outcomes" role="status" aria-live="polite">
        {outcomes.map((outcome) => (
          <p key={outcome.text} className={outcome.tone === "ok" ? "notice notice-ok" : outcome.tone === "fail" ? "callout callout-fail" : "callout callout-note"}>
            <Icon name={outcome.tone === "ok" ? "check" : outcome.tone === "fail" ? "cross" : "alert"} size={13} /> {outcome.text}
          </p>
        ))}
      </div>

      {cloud.connected ? (
        <footer className="cloud-card-actions">
          <button type="button" className="button" onClick={() => check.mutate()} disabled={check.isPending}>
            <Icon name="rerun" size={13} /> {check.isPending ? t("setup.card.testing") : t("setup.card.test")}
          </button>
          {devices.catalog ? (
            <button type="button" className="button" onClick={() => setShowDevices(true)}>
              <Icon name="phone" size={13} /> {t("setup.card.viewDevices")}
            </button>
          ) : (
            <button type="button" className="button" onClick={fetchDevices} disabled={devices.refresh.isPending}>
              <Icon name="phone" size={13} /> {devices.refresh.isPending ? t("setup.card.fetching") : t("setup.card.fetchDevices")}
            </button>
          )}
          {cloud.source === "file" ? (
            confirming ? (
              <span className="cloud-confirm" role="group" aria-label={t("setup.card.confirmLabel")}>
                <span className="small">{t("setup.card.confirm")}</span>
                <button type="button" className="button button-danger button-small" onClick={() => disconnect.mutate()} disabled={disconnect.isPending}>
                  {t("setup.card.remove")}
                </button>
                <button type="button" className="button button-ghost button-small" onClick={() => setConfirming(false)}>
                  {t("setup.card.keep")}
                </button>
              </span>
            ) : (
              <button type="button" className="button button-danger" onClick={() => setConfirming(true)}>
                {t("setup.card.disconnect")}
              </button>
            )
          ) : null}
        </footer>
      ) : null}
      {showDevices && devices.catalog ? <CloudDevicesDialog cloud={cloud} catalog={devices.catalog} refresh={devices.refresh} onClose={() => setShowDevices(false)} /> : null}
    </article>
  );
}
