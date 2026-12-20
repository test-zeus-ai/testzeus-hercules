import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, Redirect, Route, Switch, useLocation, useSearch } from "wouter";
import { BrandLockup, Wordmark } from "./components/Brand";
import { ProPromo } from "./components/ProPromo";
import { TESTZEUS_SITE, withUtm } from "./lib/links";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Icon, type IconName } from "./components/Icon";
import { LanguagePicker } from "./components/LanguagePicker";
import { Notifications } from "./components/Notifications";
import { api, UNAUTHORIZED_EVENT } from "./lib/api";
import { dissolvePage } from "./lib/pageDissolve";
import { useFont } from "./lib/font";
import { useTheme } from "./lib/theme";
import { I18nProvider, useI18n, type MessageKey } from "./lib/i18n";
import type { Health } from "./lib/types";
import { CasesScreen } from "./screens/Cases";
import { DashboardScreen } from "./screens/Dashboard";
import { EnvironmentsScreen } from "./screens/Environments";
import { ExploreScreen } from "./screens/Explore";
import { ExploreSessionScreen } from "./screens/ExploreSession";
import { IntegrationsScreen } from "./screens/Integrations";
import { SettingsScreen } from "./screens/Settings";
import { ModelsScreen } from "./screens/Models";
import { RunDetailScreen } from "./screens/RunDetail";
import { RunsScreen } from "./screens/Runs";

const NAV: Array<{ href: string; label: MessageKey; icon: IconName; match: (path: string) => boolean; beta?: boolean }> = [
  { href: "/", label: "nav.dashboard", icon: "dashboard", match: (path) => path === "/" },
  { href: "/cases", label: "nav.cases", icon: "cases", match: (path) => path.startsWith("/cases") },
  { href: "/runs", label: "nav.runs", icon: "runs", match: (path) => path.startsWith("/runs") },
  { href: "/explore", label: "nav.explore", icon: "compass", match: (path) => path.startsWith("/explore"), beta: true },
  { href: "/environments", label: "nav.environments", icon: "envs", match: (path) => path.startsWith("/environments") },
  { href: "/models", label: "nav.models", icon: "models", match: (path) => path.startsWith("/models") },
  { href: "/integrations", label: "nav.integrations", icon: "cloud", match: (path) => path.startsWith("/integrations") },
];

const SIDEBAR_KEY = "hercules.sidebar.collapsed";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_KEY) === "1";
  } catch {
    return false;
  }
}

function writeCollapsed(value: boolean): void {
  try {
    if (value) window.localStorage.setItem(SIDEBAR_KEY, "1");
    else window.localStorage.removeItem(SIDEBAR_KEY);
  } catch {
    return;
  }
}


/** The dashboard; a link to the old runs list (`/?status=failed`, `/?batch=…`) goes to `/runs` with its filters. */
function Home() {
  const search = useSearch();
  return search ? <Redirect to={`/runs?${search}`} replace /> : <DashboardScreen />;
}

function SignedOut() {
  const { t } = useI18n();
  return (
    <div className="signed-out" role="alertdialog" aria-modal="true" aria-labelledby="signed-out-title">
      <div className="signed-out-card">
        <Wordmark className="signed-out-brand" aria-hidden="true" />
        <h2 id="signed-out-title">{t("app.signedOut.title")}</h2>
        <p>{t("app.signedOut.why")}</p>
        <p>
          {t("app.signedOut.howBefore")} <code>hercules ui</code> {t("app.signedOut.howAfter")}
        </p>
        <p className="signed-out-foot">
          {t("app.signedOut.foot")}{" "}
          <a href={withUtm(TESTZEUS_SITE, "signed-out")} target="_blank" rel="noopener noreferrer">
            TestZeus
          </a>
          .
        </p>
      </div>
    </div>
  );
}

export function App() {
  return (
    <I18nProvider>
      <Shell />
    </I18nProvider>
  );
}

function Shell() {
  const { t } = useI18n();
  const [location] = useLocation();
  useTheme();
  useFont();
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [animating, setAnimating] = useState(false);
  useEffect(() => {
    if (!animating) return undefined;
    const timer = window.setTimeout(() => setAnimating(false), 320);
    return () => window.clearTimeout(timer);
  }, [animating, collapsed]);
  const toggleSidebar = () => {
    setAnimating(true);
    setCollapsed((value) => {
      writeCollapsed(!value);
      return !value;
    });
  };
  const [signedOut, setSignedOut] = useState(false);
  const health = useQuery({ queryKey: ["health"], queryFn: () => api<Health>("/api/health"), refetchInterval: 15000 });

  useEffect(() => {
    const onUnauthorized = () => setSignedOut(true);
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  const queue = health.data?.queue ?? {};
  const active = (queue.running ?? 0) + (queue.queued ?? 0);

  return (
    <div className={`shell${collapsed ? " shell-collapsed" : ""}${animating ? " shell-animating" : ""}`}>
      <a className="skip-link" href="#main">
        {t("app.skip")}
      </a>
      <aside className="sidebar">
        <button type="button" className="sidebar-toggle" onClick={toggleSidebar} aria-expanded={!collapsed} aria-label={collapsed ? t("app.sidebar.expand") : t("app.sidebar.collapse")} title={collapsed ? t("app.sidebar.expandShort") : t("app.sidebar.collapseShort")}>
          <Icon name="chevron" size={14} />
        </button>
        <Link href="/" className="brand" aria-label={t("app.brand")}>
          <BrandLockup />
        </Link>
        <nav aria-label={t("app.nav")}>
          <ul className="nav">
            {NAV.map((item) => {
              const current = item.match(location);
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className={`nav-link${current ? " nav-current" : ""}`}
                    aria-current={current ? "page" : undefined}
                    title={collapsed ? t(item.label) : undefined}
                    onClick={(event) => {
                      // A plain click to another page dissolves the current one from the click (keyboard: from the tab).
                      if (current || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                      const tab = event.currentTarget.getBoundingClientRect();
                      dissolvePage(document.getElementById("main"), event.detail > 0 ? { x: event.clientX, y: event.clientY } : { x: tab.right, y: tab.top + tab.height / 2 });
                    }}
                  >
                    <Icon name={item.icon} size={17} />
                    <span className="nav-label">{t(item.label)}</span>
                    {item.beta ? <span className="nav-beta">{t("app.beta")}</span> : null}
                    {item.href === "/runs" && active > 0 ? <span className="nav-badge" aria-label={t("app.active", { count: active })}>{active}</span> : null}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="sidebar-foot">
          <ProPromo />
          <Link
            href="/settings"
            className={`nav-link settings-link${location.startsWith("/settings") ? " nav-current" : ""}`}
            aria-current={location.startsWith("/settings") ? "page" : undefined}
            title={collapsed ? t("nav.settings") : undefined}
          >
            <Icon name="settings" size={16} />
            <span className="nav-label">{t("nav.settings")}</span>
          </Link>
          <LanguagePicker className="sidebar-lang" />
          {health.data ? (
            <p className="daemon-info" title={health.data.project_dir}>
              <span className="daemon-dot" aria-hidden="true" /> v{health.data.version}
              <span className="daemon-project">{health.data.project_dir.split("/").pop()}</span>
            </p>
          ) : health.isError ? (
            <p className="daemon-info daemon-down">{t("app.daemonDown")}</p>
          ) : null}
          <a className="made-by" href={withUtm(TESTZEUS_SITE, "made-by")} target="_blank" rel="noopener noreferrer" title={t("app.madeByTitle")}>
            <span className="nav-label">{t("app.madeBy")}</span> <Wordmark className="made-by-wordmark" aria-hidden="true" />
            <span className="visually-hidden">{t("app.madeByHidden")}</span>
          </a>
        </div>
      </aside>
      <main id="main" className="main" tabIndex={-1}>
        <ErrorBoundary resetKey={location}>
          <Switch>
            <Route path="/" component={Home} />
            <Route path="/runs" component={RunsScreen} />
            <Route path="/runs/:id">{(params) => <RunDetailScreen key={params.id} runId={params.id} />}</Route>
            <Route path="/explore" component={ExploreScreen} />
            <Route path="/explore/:id">{(params) => <ExploreSessionScreen key={params.id} sessionId={params.id} />}</Route>
            <Route path="/cases">{() => <CasesScreen />}</Route>
            <Route path="/cases/*">{(params) => <CasesScreen selected={params["*"]} />}</Route>
            <Route path="/environments" component={EnvironmentsScreen} />
            <Route path="/models" component={ModelsScreen} />
            <Route path="/integrations" component={IntegrationsScreen} />
            <Route path="/settings" component={SettingsScreen} />
            <Route>
              <section className="page">
                <h1>{t("app.notFound")}</h1>
                <p>
                  <Link href="/">{t("app.backToDashboard")}</Link>
                </p>
              </section>
            </Route>
          </Switch>
        </ErrorBoundary>
      </main>
      <Notifications />
      {signedOut ? <SignedOut /> : null}
    </div>
  );
}
