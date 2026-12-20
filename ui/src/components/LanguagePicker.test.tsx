import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Router } from "wouter";
import { memoryLocation } from "wouter/memory-location";
import { App } from "../App";
import { LOCALE_KEY } from "../lib/i18n/translate";
import type { RunView } from "../lib/types";
import { cloudsReport } from "../test/cloudFixtures";

function run(id: string, status: RunView["status"]): RunView {
  return { run_id: id, status, finished: status !== "running", created_at: "2026-11-18T10:00:00Z", steps_done: 1, last_seq: 1, run_dir: "", ui_url: "", summary: "", title: `Case ${id}` };
}

const routes: Record<string, unknown> = {
  "/api/health": { status: "ok", version: "2.0.0", project_dir: "/work/shop-tests", parallel_runs: 1, queue: {}, user: "sam", egress_policy: "hybrid" },
  "/api/runs?limit=50": { runs: [run("r_ok", "passed"), run("r_bad", "failed")] },
  "/api/runs?status=needs_approval&limit=20": { runs: [] },
  "/api/runs?status=needs_plan_approval&limit=20": { runs: [] },
  "/api/cases": { cases: [], folders: [] },
  "/api/environments": { environments: [] },
  "/api/models": { provider: "local", model: "qwen3-vl-8b", tier: "standard", egress_policy: "hybrid", parallel_runs: 1, endpoint: null, capabilities: [], modes: { pure: { available: true, reason: null }, hybrid: { available: false, key_env: "JEV", key_set: false, default_egress_allows: true, reason: null } } },
  "/api/clouds": cloudsReport(),
};

const respond = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));

beforeEach(() => {
  window.localStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url.startsWith("/api/dashboard")) return respond({ error: "not found" }, 404);
      return url in routes ? respond(routes[url]) : respond({ error: "not found" }, 404);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  document.documentElement.lang = "en";
});

function renderApp() {
  const location = memoryLocation({ path: "/" });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Router hook={location.hook} searchHook={location.searchHook}>
        <App />
      </Router>
    </QueryClientProvider>,
  );
}

describe("the language picker", () => {
  it("switches the dashboard and the menu to Simplified Chinese, and remembers it", async () => {
    renderApp();
    expect(await screen.findByRole("region", { name: "Recent runs" })).toBeTruthy();
    expect(document.documentElement.lang).toBe("en");

    fireEvent.change(screen.getByRole("combobox", { name: "Language" }), { target: { value: "zh-CN" } });

    const recent = await screen.findByRole("region", { name: "最近的运行" });
    expect(within(recent).getByText("通过")).toBeTruthy(); // the status chip
    expect(screen.getByRole("button", { name: /开始运行/ })).toBeTruthy();
    const nav = within(screen.getByRole("navigation", { name: "主导航" }));
    expect(nav.getAllByRole("link").map((link) => link.textContent).slice(0, 3)).toEqual(["仪表盘", "用例", "运行记录"]);
    expect(screen.queryByRole("region", { name: "Recent runs" })).toBeNull();
    // User content is never translated.
    expect(within(recent).getByText("Case r_ok")).toBeTruthy();
    expect(window.localStorage.getItem(LOCALE_KEY)).toBe("zh-CN");
    expect(document.documentElement.lang).toBe("zh-CN");

    fireEvent.change(screen.getByRole("combobox", { name: "语言" }), { target: { value: "en" } });
    expect(await screen.findByRole("region", { name: "Recent runs" })).toBeTruthy();
    expect(window.localStorage.getItem(LOCALE_KEY)).toBe("en");
  });

  it("stays in the collapsed sidebar as a compact globe that still switches", async () => {
    renderApp();
    await screen.findByRole("region", { name: "Recent runs" });
    fireEvent.click(screen.getByRole("button", { name: "Collapse the sidebar" }));
    const picker = screen.getByRole("combobox", { name: "Language" });
    expect(picker.closest(".lang-picker")?.querySelector(".lang-short")?.textContent).toBe("EN");
    fireEvent.change(picker, { target: { value: "zh-CN" } });
    expect(await screen.findByRole("region", { name: "最近的运行" })).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "语言" }).closest(".lang-picker")?.querySelector(".lang-short")?.textContent).toBe("中");
    expect(screen.getByRole("button", { name: "展开侧边栏" })).toBeTruthy();
  });

  it("starts in the remembered language", async () => {
    window.localStorage.setItem(LOCALE_KEY, "zh-CN");
    renderApp();
    expect(await screen.findByRole("region", { name: "最近的运行" })).toBeTruthy();
  });

  it("starts from the browser's language when nothing is remembered", async () => {
    vi.spyOn(window.navigator, "language", "get").mockReturnValue("zh-TW");
    renderApp();
    expect(await screen.findByRole("region", { name: "最近的运行" })).toBeTruthy();
    expect(document.documentElement.lang).toBe("zh-CN");
    vi.restoreAllMocks();
  });

  it("ignores a stored value it does not know", async () => {
    window.localStorage.setItem(LOCALE_KEY, "klingon");
    renderApp();
    expect(await screen.findByRole("region", { name: "Recent runs" })).toBeTruthy();
  });
});
