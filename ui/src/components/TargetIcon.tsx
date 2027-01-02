import { browserChoiceLabel } from "../lib/browserOptionsForm";
import { useI18n } from "../lib/i18n";
import type { Environment } from "../lib/types";
import { Icon, type IconName } from "./Icon";

const BROWSER_ICONS: Record<string, IconName> = { "": "chrome", chromium: "chrome", chrome: "chrome", msedge: "edge", firefox: "firefox", webkit: "compass" };

/** What an environment drives: a native app (iOS, Android), a desktop editor or a web app in one browser. */
export function TargetIcon({ env, size = 16 }: { env: Environment; size?: number }) {
  const i18n = useI18n();
  const { t } = i18n;
  const browser = env.browser ?? "";
  const kind = env.desktop ? "desktop" : env.mobile ? (env.mobile.platform === "ios" ? "ios" : "android") : "web";
  const browserName = browserChoiceLabel(browser, i18n);
  const label = kind === "desktop" ? t("setup.target.desktop") : kind === "ios" ? t("setup.target.ios") : kind === "android" ? t("setup.target.android") : t("setup.target.web", { browser: browserName, url: env.base_url ?? "" });
  const icon: IconName = kind === "desktop" ? "pen" : kind === "ios" ? "apple" : kind === "android" ? "android" : (BROWSER_ICONS[browser] ?? "envs");
  return (
    <span className={`env-target env-target-${kind}`} title={label}>
      <Icon name={icon} size={size} label={label} />
    </span>
  );
}
