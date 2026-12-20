import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { relativeTime } from "../dashboard";
import { agentName, formatTime, localZoneName } from "../format";
import { rich } from "./rich";
import { EN, intlLocale, translator } from "./translate";

const zh = translator("zh-CN");

afterEach(() => vi.restoreAllMocks());

describe("dates in the English UI keep the browser's regional format", () => {
  it("hands Intl no locale for English and the locale for Chinese", () => {
    expect(intlLocale("en")).toBeUndefined();
    expect(EN.intl).toBeUndefined();
    expect(intlLocale("zh-CN")).toBe("zh-CN");
    expect(zh.intl).toBe("zh-CN");
  });

  it("formats times and dates with the browser's locale in English", () => {
    const time = vi.spyOn(Date.prototype, "toLocaleTimeString");
    const date = vi.spyOn(Date.prototype, "toLocaleDateString");
    formatTime("2020-01-02T09:22:05Z", EN.intl);
    relativeTime("2020-01-02T09:22:05Z", Date.parse("2026-11-18T12:00:00Z"), EN);
    expect(time.mock.calls.every(([locale]) => locale === undefined)).toBe(true);
    expect(date.mock.calls.every(([locale]) => locale === undefined)).toBe(true);
    formatTime("2020-01-02T09:22:05Z", zh.intl);
    expect(time.mock.calls.at(-1)?.[0]).toBe("zh-CN");
  });
});

describe("fallback names come from the translator", () => {
  it("names an unknown coding agent in the UI's language", () => {
    expect(agentName(null)).toBe("a coding agent");
    expect(agentName("other", zh)).toBe("编码智能体");
    expect(agentName("codex", zh)).toBe("Codex");
  });

  it("names the local time zone in the UI's language when Intl has no short name", () => {
    vi.spyOn(Intl.DateTimeFormat.prototype, "formatToParts").mockReturnValue([]);
    expect(localZoneName(new Date())).toBe("local time");
    expect(localZoneName(new Date(), zh)).toBe("本地时间");
  });
});

describe("sentences with a link or code are one key", () => {
  it("leaves no stray spaces in Chinese", () => {
    const { container } = render(<p>{rich(zh.t("run.recordingFallback"), { link: <a href="/v.webm">{zh.t("run.recordingDownloadIt")}</a> })}</p>);
    expect(container.textContent).toBe("你的浏览器无法播放此录像，请下载后观看。");
    expect(container.querySelector("a")?.textContent).toBe("下载");
  });

  it("reads naturally in English", () => {
    const { container } = render(<p>{rich(EN.t("app.signedOut.how"), { command: <code>hercules ui</code> })}</p>);
    expect(container.textContent).toBe("Run hercules ui in a terminal to get a new one-time sign-in link.");
  });

  it("keeps an unknown placeholder as written", () => {
    const { container } = render(<p>{rich("a {x} b {y}", { x: <b>X</b> })}</p>);
    expect(container.textContent).toBe("a X b {y}");
  });

  it("has no key pairs split before and after an element", async () => {
    const { en } = await import("./en");
    expect(Object.keys(en).filter((key) => /(Before|After|Middle)$/.test(key) && !/^(delta\.(week|days)Before|run\.debug\.pausedBefore|run\.plan\.reviewBefore|qual\.visual\.alt(Before|After))$/.test(key))).toEqual([]);
  });
});
