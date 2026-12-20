import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Icon } from "../components/Icon";
import { api } from "../lib/api";
import { isModelsReport } from "../lib/guards";
import { useI18n, type MessageKey, rich } from "../lib/i18n";
import type { ModelsReport } from "../lib/types";

/** A translated sentence with React nodes in its {placeholders} (code, links, bold names). */
function YesNo({ value, yes, no }: { value: boolean | null | undefined; yes?: string; no?: string }) {
  const { t } = useI18n();
  if (value === null || value === undefined) return <span className="muted">{t("common.unknown")}</span>;
  return (
    <span className={value ? "text-pass" : "text-fail"}>
      <Icon name={value ? "check" : "cross"} size={12} /> {value ? (yes ?? t("setup.models.yes")) : (no ?? t("setup.models.no"))}
    </span>
  );
}

const EGRESS_TEXT: Record<string, MessageKey> = {
  local: "setup.models.egress.local",
  "hybrid-text": "setup.models.egress.hybridText",
  hybrid: "setup.models.egress.hybrid",
};

export function ModelsScreen() {
  const { t, locale } = useI18n();
  const [probe, setProbe] = useState(false);
  const report = useQuery({ queryKey: ["models", probe], queryFn: () => api<ModelsReport>(`/api/models${probe ? "?probe=true" : ""}`, { guard: isModelsReport }), staleTime: probe ? 60_000 : 5_000 });
  const data = report.data;
  const doctor = data?.doctor;

  return (
    <section className="page" aria-labelledby="models-title">
      <header className="page-head">
        <div>
          <h1 id="models-title">{t("nav.models")}</h1>
          <p className="page-sub">{t("setup.models.sub")}</p>
        </div>
        <button type="button" className="button" onClick={() => (probe ? void report.refetch() : setProbe(true))} disabled={report.isFetching}>
          <Icon name="rerun" size={14} /> {report.isFetching && probe ? t("setup.models.checking") : t("setup.models.runDoctor")}
        </button>
      </header>
      {report.isError ? <p className="callout callout-fail">{t("setup.models.readError", { message: (report.error as Error).message })}</p> : null}
      {!data ? <p className="muted">{t("common.loading")}</p> : null}
      {data ? (
        <div className="cards">
          <section className="panel card" aria-labelledby="server-title">
            <h2 id="server-title">{t("setup.models.local")}</h2>
            <dl className="kv">
              <dt>{t("setup.models.provider")}</dt>
              <dd className="mono">{data.provider}</dd>
              <dt>{t("setup.models.model")}</dt>
              <dd className="mono">{data.model}</dd>
              <dt>{t("setup.models.endpoint")}</dt>
              <dd className="mono">{data.endpoint ? data.endpoint.base_url : t("setup.models.notConfigured")}</dd>
              <dt>{t("setup.models.onMachine")}</dt>
              <dd>
                <YesNo value={data.endpoint?.is_local} />
              </dd>
              <dt>{t("setup.models.tier")}</dt>
              <dd>
                {doctor?.tier?.name ?? data.tier}
                {doctor?.tier ? <span className="muted"> {t("setup.models.context", { tokens: doctor.tier.context_tokens.toLocaleString(locale) })}</span> : null}
              </dd>
              <dt>{t("setup.models.parallel")}</dt>
              <dd>{data.parallel_runs}</dd>
            </dl>
          </section>

          <section className="panel card" aria-labelledby="modes-title">
            <h2 id="modes-title">{t("setup.models.modes")}</h2>
            <div className="mode">
              <h3>
                Pure <YesNo value={data.modes.pure.available} yes={t("setup.models.available")} no={t("setup.models.unavailable")} />
              </h3>
              <p className="muted">{t("setup.models.pureAbout")}</p>
              {data.modes.pure.reason ? <p className="small">{data.modes.pure.reason}</p> : null}
            </div>
            <div className="mode">
              <h3>
                Hybrid <YesNo value={data.modes.hybrid.available} yes={t("setup.models.available")} no={t("setup.models.unavailable")} />
              </h3>
              <p className="muted">{t("setup.models.hybridAbout")}</p>
              <dl className="kv">
                <dt>{t("setup.models.jevKey")}</dt>
                <dd>
                  <code>{data.modes.hybrid.key_env}</code> <YesNo value={data.modes.hybrid.key_set} yes={t("setup.models.set")} no={t("setup.models.notSet")} />
                </dd>
              </dl>
              <p className="small muted">{t("setup.models.keyNote")}</p>
              {data.modes.hybrid.reason ? <p className="small">{data.modes.hybrid.reason}</p> : null}
            </div>
          </section>

          <section className="panel card" aria-labelledby="egress-title">
            <h2 id="egress-title">{t("setup.models.egress")}</h2>
            <p className="egress-value">
              <span className={`tag tag-egress-${data.egress_policy}`}>{data.egress_policy}</span>
            </p>
            <p>{EGRESS_TEXT[data.egress_policy] ? t(EGRESS_TEXT[data.egress_policy]) : ""}</p>
            <h3>{t("setup.models.howChange")}</h3>
            <ul className="howto">
              <li>
                {rich(t("setup.models.forProject"), { file: <code>.hercules/config.yaml</code> })}
                <pre className="code-block">{`egress:\n  policy: hybrid-text`}</pre>
              </li>
              <li>
                {rich(t("setup.models.forDaemon"), { command: <code>HERCULES_EGRESS=hybrid-text hercules serve</code> })}
              </li>
              <li>
                {rich(t("setup.models.forRun"), { dialog: <em>{t("dash.start")}</em>, command: <code>hercules run --egress …</code> })}
              </li>
            </ul>
            <p className="small muted">{t("setup.models.restartNote")}</p>
          </section>

          <section className="panel card card-wide" aria-labelledby="caps-title">
            <h2 id="caps-title">{t("setup.models.caps")}</h2>
            {data.capabilities.length === 0 && !doctor?.capabilities ? (
              <p className="empty-note">{rich(t("setup.models.noProbe"), { command: <code>hercules doctor</code> })}</p>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">{t("setup.models.server")}</th>
                      <th scope="col">{t("setup.models.model")}</th>
                      <th scope="col" className="num">
                        {t("setup.models.contextCol")}
                      </th>
                      <th scope="col">{t("setup.models.tools")}</th>
                      <th scope="col">{t("setup.models.jsonSchema")}</th>
                      <th scope="col">{t("setup.models.images")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.capabilities.map((cap) => (
                      <tr key={`${cap.base_url}-${cap.model_id}`}>
                        <td className="mono">
                          {cap.base_url}
                          {cap.server_version ? <span className="muted"> · {cap.server_version}</span> : null}
                        </td>
                        <td className="mono">{cap.model_id ?? "–"}</td>
                        <td className="num">{cap.context_tokens ? cap.context_tokens.toLocaleString(locale) : "–"}</td>
                        <td>
                          <YesNo value={cap.supports_tools} />
                        </td>
                        <td>
                          <YesNo value={cap.supports_json_schema} />
                        </td>
                        <td>{cap.image_mode ?? "–"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {doctor ? (
            <section className="panel card card-wide" aria-labelledby="doctor-title">
              <h2 id="doctor-title">
                {t("setup.models.doctor")} <span className={`tag tag-check-${doctor.status}`}>{doctor.status}</span>
              </h2>
              {doctor.detail ? <p>{doctor.detail}</p> : null}
              <ul className="checks">
                {(doctor.checks ?? []).map((check) => (
                  <li key={check.name} className={`check check-${check.status}`}>
                    <span className={`tag tag-check-${check.status}`}>{check.status}</span>
                    <span className="check-name">{check.name}</span>
                    <span className="check-detail">{check.detail}</span>
                    {check.fix ? <span className="check-fix">{t("setup.models.fix", { fix: check.fix })}</span> : null}
                  </li>
                ))}
              </ul>
            </section>
          ) : (
            <p className="muted small card-wide">{t("setup.models.doctorNote")}</p>
          )}
        </div>
      ) : null}
    </section>
  );
}
