import { useQuery } from "@tanstack/react-query";
import { Link } from "wouter";
import { CloudCard } from "../components/CloudCard";
import { Icon } from "../components/Icon";
import { api } from "../lib/api";
import { shortPath } from "../lib/format";
import { isCloudsReport } from "../lib/guards";
import { useI18n, rich } from "../lib/i18n";
import type { CloudsReport } from "../lib/types";

/** A translated sentence with React nodes in its {placeholders} (code, links, bold names). */
export function IntegrationsScreen() {
  const { t } = useI18n();
  const report = useQuery({ queryKey: ["clouds"], queryFn: () => api<CloudsReport>("/api/clouds", { guard: isCloudsReport }) });
  const data = report.data;
  return (
    <section className="page" aria-labelledby="integrations-title">
      <header className="page-head">
        <div>
          <h1 id="integrations-title">{t("nav.integrations")}</h1>
          <p className="page-sub">{t("setup.int.sub")}</p>
        </div>
      </header>
      {report.isError ? <p className="callout callout-fail">{t("setup.int.readError", { message: (report.error as Error).message })}</p> : null}
      {!data && !report.isError ? <p className="muted">{t("common.loading")}</p> : null}
      {data && !data.egress_allows ? (
        <p className="callout callout-warn" role="note">
          <Icon name="alert" size={14} /> {rich(t("setup.int.local"), { local: <strong>local</strong> })}{" "}
          <Link href="/models">{t("setup.int.howEgress")}</Link>
        </p>
      ) : null}
      {data ? (
        <>
          <div className="cards cloud-cards">
            {data.clouds.map((cloud) => (
              <CloudCard key={cloud.id} cloud={cloud} />
            ))}
          </div>
          <p className="muted small cloud-footnote">
            <Icon name="key" size={12} />{" "}
            {rich(t("setup.int.keys"), {
              file: (
                <span className="mono" title={data.keys_file}>
                  {shortPath(data.keys_file)}
                </span>
              ),
            })}
          </p>
        </>
      ) : null}
    </section>
  );
}
