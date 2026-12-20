import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { api, remove, upload } from "../lib/api";
import type { StepFiles } from "../lib/types";
import { pathUrl } from "../lib/caseTree";
import { useI18n, rich } from "../lib/i18n";

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

type Owner = "environment" | "case";

const ROUTE: Record<Owner, string> = { environment: "environments", case: "cases" };

export function EnvironmentFiles({ environment }: { environment: string | null }) {
  return <StepFilesEditor owner="environment" name={environment} />;
}

export function CaseFiles({ name }: { name: string | null }) {
  return <StepFilesEditor owner="case" name={name} />;
}

function StepFilesEditor({ owner, name }: { owner: Owner; name: string | null }) {
  const { t, locale } = useI18n();
  const client = useQueryClient();
  const input = useRef<HTMLInputElement | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [pending, setPending] = useState<File[]>([]);
  const path = name ? `/api/${ROUTE[owner]}/${pathUrl(name)}/files` : "";
  const queryKey = [`${owner}-files`, name];
  const listing = useQuery({ queryKey, queryFn: () => api<StepFiles>(path), enabled: Boolean(name) });
  const add = useMutation({
    mutationFn: async (files: File[]) => {
      const failed: string[] = [];
      for (const file of files) {
        try {
          await upload<StepFiles>(`${path}/${encodeURIComponent(file.name)}`, file);
        } catch (error) {
          failed.push(`${file.name}: ${(error as Error).message}`);
        }
      }
      return failed;
    },
    onSuccess: (failed) => {
      setProblems(failed);
      void client.invalidateQueries({ queryKey });
    },
  });
  const drop = useMutation({
    mutationFn: (file: string) => remove<StepFiles>(`${path}/${encodeURIComponent(file)}`),
    onSuccess: () => void client.invalidateQueries({ queryKey }),
    onError: (error) => setProblems([(error as Error).message]),
  });
  useEffect(() => {
    if (!name || pending.length === 0) return;
    const files = pending;
    setPending([]);
    add.mutate(files);
  }, [name, pending, add]);
  const choose = (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!files.length) return;
    if (name) add.mutate(files);
    else setPending((current) => [...current.filter((file) => !files.some((chosen) => chosen.name === file.name)), ...files]);
  };
  const files = listing.data?.files ?? [];
  // Sentences sit apart with a space in English; Chinese runs them together after its full stop.
  const gap = locale === "en" ? " " : "";
  return (
    <fieldset className="data-editor env-files">
      <legend>{t("run.files.legend")}</legend>
      <p className="field-help">
        {rich(t("run.files.attach"), { example: <span className="mono">I upload &quot;case.png&quot; to &quot;Photo&quot;</span> })}
        {gap}
        {owner === "case" ? t("run.files.caseOrder") : t("run.files.envOrder")}
        {gap}
        {t("run.files.limits", {
          max: listing.data?.max_files ?? 20,
          dir: owner === "case" ? `.hercules/case-files/${listing.data?.case ?? "<case id>"}/` : `.hercules/files/${name ?? "<environment>"}/`,
        })}
      </p>
      {files.length || pending.length ? (
        <ul className="env-file-list">
          {files.map((file) => (
            <li key={file.name}>
              <span className="mono">{file.name}</span>
              <span className="muted small">{fileSize(file.size)}</span>
              <button type="button" className="icon-button" onClick={() => drop.mutate(file.name)} aria-label={t("run.files.remove", { name: file.name })} disabled={drop.isPending}>
                ×
              </button>
            </li>
          ))}
          {pending.map((file) => (
            <li key={`pending-${file.name}`}>
              <span className="mono">{file.name}</span>
              <span className="muted small">
                {fileSize(file.size)} · {owner === "case" ? t("run.files.addedOnSaveCase") : t("run.files.addedOnSaveEnv")}
              </span>
              <button type="button" className="icon-button" onClick={() => setPending((current) => current.filter((item) => item !== file))} aria-label={t("run.files.remove", { name: file.name })}>
                ×
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <label className="visually-hidden" htmlFor={`${owner}-files-input`}>
        {t("run.files.addLabel")}
      </label>
      <input ref={input} id={`${owner}-files-input`} className="visually-hidden" type="file" multiple onChange={choose} />
      <button type="button" className="button button-small" onClick={() => input.current?.click()} disabled={add.isPending}>
        {add.isPending ? t("run.files.adding") : t("run.files.add")}
      </button>
      {problems.map((problem) => (
        <p key={problem} className="field-error" role="alert">
          {problem}
        </p>
      ))}
    </fieldset>
  );
}
