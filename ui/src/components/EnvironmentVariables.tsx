import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type KeyboardEvent } from "react";
import { api, put, remove } from "../lib/api";
import type { FormDatum } from "../lib/caseForm";
import { secretVariables } from "../lib/environmentForm";
import { useI18n, type MessageKey } from "../lib/i18n";
import type { SecretSource, SecretStatus } from "../lib/types";
import { Icon } from "./Icon";

const SOURCE_LABEL: Record<SecretSource, MessageKey> = {
  env: "setup.env.source.env",
  file: "setup.env.source.file",
  none: "setup.env.source.none",
};

type Outcome = { tone: "ok" | "fail" | "note"; text: string };

function SecretValueForm({ name, source }: { name: string; source: SecretSource }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const [value, setValue] = useState("");
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const refresh = () => void client.invalidateQueries({ queryKey: ["secrets"] });
  const save = useMutation({
    mutationFn: () => put<SecretStatus & { note: string | null }>(`/api/secrets/${name}`, { value }),
    onSuccess: (saved) => {
      setValue("");
      setOutcome(saved.note ? { tone: "note", text: saved.note } : { tone: "ok", text: t("setup.var.savedValue", { name }) });
      refresh();
    },
    onError: (error) => setOutcome({ tone: "fail", text: (error as Error).message }),
  });
  const forget = useMutation({
    mutationFn: () => remove<SecretStatus & { removed: boolean }>(`/api/secrets/${name}`),
    onSuccess: () => {
      setOutcome({ tone: "note", text: t("setup.var.removed", { name }) });
      refresh();
    },
    onError: (error) => setOutcome({ tone: "fail", text: (error as Error).message }),
  });
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (value) save.mutate();
  };
  return (
    <div className="secret-value" role="group" aria-label={t("setup.var.saveFor", { name })}>
      <label className="visually-hidden" htmlFor={`secret-${name}`}>
        {t("setup.var.valueOf", { name })}
      </label>
      <input id={`secret-${name}`} type="password" value={value} onChange={(event) => setValue(event.target.value)} onKeyDown={onKeyDown} autoComplete="off" spellCheck={false} placeholder={source === "file" ? t("setup.var.replacePlaceholder") : t("setup.var.pastePlaceholder")} />
      <button type="button" className="button button-small" onClick={() => save.mutate()} disabled={!value || save.isPending}>
        {t("setup.var.saveValue")}
      </button>
      {source === "file" ? (
        <button type="button" className="button button-small button-ghost" onClick={() => forget.mutate()} disabled={forget.isPending}>
          {t("setup.var.removeValue")}
        </button>
      ) : null}
      {outcome ? (
        <span className={outcome.tone === "fail" ? "field-error" : "field-help"} role={outcome.tone === "fail" ? "alert" : "status"}>
          {outcome.text}
        </span>
      ) : null}
    </div>
  );
}

export function EnvironmentVariables({ rows, errors, onChange }: { rows: FormDatum[]; errors: Record<string, string>; onChange: (rows: FormDatum[]) => void }) {
  const { t } = useI18n();
  const secrets = secretVariables(rows);
  const status = useQuery({
    queryKey: ["secrets", secrets.join(",")],
    queryFn: () => api<{ secrets: SecretStatus[]; file: string }>(`/api/secrets?names=${encodeURIComponent(secrets.join(","))}`),
    enabled: secrets.length > 0,
  });
  const sources = new Map((status.data?.secrets ?? []).map((item) => [item.name, item.source]));
  const setRow = (offset: number, change: Partial<FormDatum>) => onChange(rows.map((row, index) => (index === offset ? { ...row, ...change } : row)));
  return (
    <fieldset className="data-editor env-variables">
      <legend>{t("setup.env.varsSecrets")}</legend>
      <p className="field-help">
        {t("setup.var.help", { braces: "{{name}}", file: status.data?.file ?? "~/.hercules/secrets.env" })}
      </p>
      {rows.map((row, offset) => {
        const keyError = errors[`variables.${offset}.key`];
        const valueError = errors[`variables.${offset}.value`];
        const variable = row.value.trim();
        const source = row.secret ? sources.get(variable) : undefined;
        return (
          <div key={offset} className="data-row-group">
            <div className="data-row">
              <label className="visually-hidden" htmlFor={`env-var-${offset}-key`}>
                {t("setup.var.name")}
              </label>
              <input id={`env-var-${offset}-key`} className="mono" value={row.key} placeholder={t("setup.var.namePlaceholder")} onChange={(event) => setRow(offset, { key: event.target.value })} aria-invalid={Boolean(keyError)} />
              <label className="visually-hidden" htmlFor={`env-var-${offset}-value`}>
                {row.secret ? t("setup.var.envVar") : t("setup.var.value")}
              </label>
              <input
                id={`env-var-${offset}-value`}
                className={row.secret ? "mono" : undefined}
                value={row.value}
                placeholder={row.secret ? "ENV_VAR_NAME" : t("setup.var.valuePlaceholder")}
                onChange={(event) => setRow(offset, { value: event.target.value })}
                aria-invalid={Boolean(valueError)}
              />
              <label className="field-check">
                <input type="checkbox" checked={row.secret} onChange={(event) => setRow(offset, { secret: event.target.checked })} /> {t("setup.var.secret")}
              </label>
              <button type="button" className="icon-button" onClick={() => onChange(rows.filter((_, index) => index !== offset))} aria-label={t("setup.var.remove", { name: row.key || t("setup.var.variable") })}>
                ×
              </button>
              {keyError || valueError ? (
                <span className="field-error data-error" role="alert">
                  {keyError ?? valueError}
                </span>
              ) : null}
            </div>
            {row.secret && source ? (
              <div className="secret-status">
                <span className={`tag mono secret-source secret-source-${source}`}>
                  <Icon name="key" size={11} /> {variable}: {t(SOURCE_LABEL[source])}
                </span>
                {source !== "env" ? <SecretValueForm name={variable} source={source} /> : null}
              </div>
            ) : null}
          </div>
        );
      })}
      <button type="button" className="button button-small" onClick={() => onChange([...rows, { key: "", value: "", secret: false }])}>
        {t("setup.var.add")}
      </button>
    </fieldset>
  );
}
