import { useQuery } from "@tanstack/react-query";
import { Icon, type IconName } from "../components/Icon";
import { LanguagePicker } from "../components/LanguagePicker";
import { api } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { useI18n, type MessageKey } from "../lib/i18n";
import { docsUrl } from "../lib/links";
import { useFont, type FontChoice } from "../lib/font";
import { useTheme, type ThemeChoice } from "../lib/theme";
import type { Health } from "../lib/types";

const DOCS: { page: string; title: MessageKey; about: MessageKey }[] = [
  { page: "index.md", title: "docs.index", about: "docs.indexAbout" },
  { page: "tester-ui-quick-start.md", title: "docs.quickStart", about: "docs.quickStartAbout" },
  { page: "gherkin.md", title: "docs.gherkin", about: "docs.gherkinAbout" },
  { page: "writing-tests.md", title: "docs.writing", about: "docs.writingAbout" },
  { page: "running-tests.md", title: "docs.running", about: "docs.runningAbout" },
  { page: "explore.md", title: "docs.explore", about: "docs.exploreAbout" },
  { page: "modes-and-privacy.md", title: "docs.modes", about: "docs.modesAbout" },
  { page: "troubleshooting.md", title: "docs.troubleshooting", about: "docs.troubleshootingAbout" },
];

// Font names stay as they are; only "System" is a word.
const FONTS: { value: FontChoice; label: string | MessageKey; family: string; help: MessageKey }[] = [
  { value: "manrope", label: "Manrope", family: '"Manrope", sans-serif', help: "settings.font.manropeHelp" },
  { value: "inter", label: "Inter", family: '"Inter", sans-serif', help: "settings.font.interHelp" },
  { value: "atkinson", label: "Atkinson Hyperlegible", family: '"Atkinson Hyperlegible", sans-serif', help: "settings.font.atkinsonHelp" },
  { value: "system", label: "settings.font.system", family: "system-ui, sans-serif", help: "settings.font.systemHelp" },
];

const THEMES: { value: ThemeChoice; label: MessageKey; icon: IconName; help: MessageKey }[] = [
  { value: "system", label: "settings.theme.system", icon: "auto", help: "settings.theme.systemHelp" },
  { value: "light", label: "settings.theme.light", icon: "sun", help: "settings.theme.lightHelp" },
  { value: "dark", label: "settings.theme.dark", icon: "moon", help: "settings.theme.darkHelp" },
];

function Detail({ label, value, mono = true }: { label: string; value: string | number | null | undefined; mono?: boolean }) {
  const { t } = useI18n();
  return (
    <>
      <dt>{label}</dt>
      <dd className={mono ? "mono" : undefined}>{value === null || value === undefined || value === "" ? <span className="muted">{t("common.unknown")}</span> : value}</dd>
    </>
  );
}

export function SettingsScreen() {
  const { t, locale } = useI18n();
  const fontLabel = (label: string) => (label.startsWith("settings.") ? t(label as MessageKey) : label);
  const [theme, , setTheme] = useTheme();
  const [font, setFont] = useFont();
  const chosenFont = FONTS.find((item) => item.value === font) ?? FONTS[0];
  const health = useQuery({ queryKey: ["health"], queryFn: () => api<Health>("/api/health") });
  const info = health.data;
  const chosen = THEMES.find((item) => item.value === theme) ?? THEMES[0];

  return (
    <section className="page" aria-labelledby="settings-title">
      <header className="page-head">
        <div>
          <h1 id="settings-title">{t("nav.settings")}</h1>
          <p className="page-sub">{t("settings.sub")}</p>
        </div>
      </header>
      <div className="cards settings-cards">
        <section className="panel card" aria-labelledby="appearance-title">
          <h2 id="appearance-title">{t("settings.appearance")}</h2>
          <div className="settings-group">
            <LanguagePicker className="settings-lang" showLabel />
            <p className="small muted settings-note">{t("lang.help")}</p>
          </div>
          <div className="settings-group">
            <h3 id="theme-title">{t("settings.theme")}</h3>
            <div className="segmented" role="radiogroup" aria-labelledby="theme-title">
              {THEMES.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  role="radio"
                  aria-checked={theme === item.value}
                  className={`segment${theme === item.value ? " segment-on" : ""}`}
                  onClick={() => setTheme(item.value)}
                >
                  <Icon name={item.icon} size={14} /> {t(item.label)}
                </button>
              ))}
            </div>
            <p className="small muted settings-note">{t(chosen.help)}</p>
          </div>
          <div className="settings-group">
            <h3 id="font-title">{t("settings.font")}</h3>
            <div className="segmented" role="radiogroup" aria-labelledby="font-title">
              {FONTS.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  role="radio"
                  aria-checked={font === item.value}
                  className={`segment${font === item.value ? " segment-on" : ""}`}
                  style={{ fontFamily: item.family }}
                  onClick={() => setFont(item.value)}
                >
                  {fontLabel(item.label)}
                </button>
              ))}
            </div>
            <p className="small muted settings-note">{t(chosenFont.help)} {t("settings.font.mono")}</p>
          </div>
        </section>

        <section className="panel card" aria-labelledby="details-title">
          <h2 id="details-title">{t("settings.details")}</h2>
          {health.isError ? <p className="callout callout-fail">{t("settings.daemonError", { message: (health.error as Error).message })}</p> : null}
          {!info && !health.isError ? <p className="muted">{t("common.loading")}</p> : null}
          {info ? (
            <dl className="kv">
              <Detail label={t("settings.user")} value={info.user} />
              <Detail label={t("settings.computer")} value={info.host} />
              <Detail label={t("settings.project")} value={info.project_dir} />
              <Detail label={t("settings.home")} value={info.home_dir} />
              <Detail label={t("settings.version")} value={info.version} />
              <Detail label={t("settings.daemon")} value={info.ui_url} />
              <Detail label={t("settings.started")} value={info.started_at ? formatDateTime(info.started_at, locale) : null} mono={false} />
              <Detail label={t("settings.process")} value={info.pid} />
              <Detail label={t("settings.parallel")} value={info.parallel_runs} />
              <Detail label={t("settings.egress")} value={info.egress_policy} />
            </dl>
          ) : null}
          <p className="small muted settings-note">{t("settings.detailsNote")}</p>
        </section>

        <section className="panel card card-wide" aria-labelledby="docs-title">
          <h2 id="docs-title">{t("settings.docs")}</h2>
          <ul className="docs-list">
            {DOCS.map((doc) => (
              <li key={doc.page}>
                <a href={docsUrl(doc.page)} target="_blank" rel="noopener noreferrer">
                  {t(doc.title)}
                  {" "}
                  <span className="visually-hidden">{t("common.newTab")}</span>
                </a>
                <span className="small muted">{t(doc.about)}</span>
              </li>
            ))}
          </ul>
          <p className="small muted settings-note">{t("settings.docsNote")}</p>
        </section>
      </div>
    </section>
  );
}
