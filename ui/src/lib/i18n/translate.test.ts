import { afterEach, describe, expect, it } from "vitest";
import { relativeTime, runsDelta } from "../dashboard";
import { en } from "./en";
import { createTranslator, detectLocale, DICTIONARIES, EN, interpolate, translator } from "./translate";

describe("t()", () => {
  const zh = translator("zh-CN");
  const saved = DICTIONARIES["zh-CN"]["nav.runs"];

  afterEach(() => {
    (DICTIONARIES["zh-CN"] as Record<string, string | undefined>)["nav.runs"] = saved;
  });

  it("returns the locale's text", () => {
    expect(EN.t("nav.dashboard")).toBe("Dashboard");
    expect(zh.t("nav.dashboard")).toBe("仪表盘");
  });

  it("falls back to English for a key the locale does not have", () => {
    delete (DICTIONARIES["zh-CN"] as Record<string, string | undefined>)["nav.runs"];
    expect(createTranslator("zh-CN").t("nav.runs")).toBe("Runs");
  });

  it("fills placeholders, and leaves an unknown one as it is", () => {
    expect(EN.t("dash.numbersError", { message: "timeout" })).toBe("Could not read the numbers: timeout");
    expect(zh.t("dash.numbersError", { message: "timeout" })).toBe("无法读取统计数据：timeout");
    expect(EN.t("dash.numbersError")).toBe("Could not read the numbers: {message}");
    expect(interpolate("{a} and {b}", { a: "x" })).toBe("x and {b}");
  });

  it("writes numbers without grouping, so ids and years read as they are", () => {
    expect(interpolate("{n}", { n: 12345 }, "en")).toBe("12345");
    expect(interpolate("{n}", { n: 1.5 }, "zh-CN")).toBe("1.5");
  });
});

describe("tn()", () => {
  it("picks the English plural form for the count", () => {
    expect(EN.tn("dash.cases", 1)).toBe("1 case");
    expect(EN.tn("dash.cases", 0)).toBe("0 cases");
    expect(EN.tn("dash.cases", 2)).toBe("2 cases");
  });

  it("uses Chinese's single form for every count", () => {
    const zh = translator("zh-CN");
    expect(zh.tn("dash.cases", 1)).toBe("1 个用例");
    expect(zh.tn("dash.cases", 5)).toBe("5 个用例");
  });

  it("passes extra placeholders through", () => {
    expect(EN.tn("chart.day", 1, { when: "Mon", passed: 1, failed: 0, other: 0 })).toBe("Mon: 1 run (1 passed, 0 failed, 0 other)");
  });
});

describe("detectLocale()", () => {
  it.each([
    ["zh-CN", "zh-CN"],
    ["zh-TW", "zh-CN"],
    ["zh", "zh-CN"],
    ["en-US", "en"],
    ["fr-FR", "en"],
    [undefined, "en"],
  ] as const)("%s -> %s", (language, expected) => {
    expect(detectLocale(language)).toBe(expected);
  });
});

describe("helpers take the translator", () => {
  it("writes relative times and deltas in Chinese", () => {
    const zh = translator("zh-CN");
    const now = Date.parse("2026-11-18T12:00:00Z");
    expect(relativeTime("2026-11-18T11:56:00Z", now, zh)).toBe("4 分钟前");
    expect(relativeTime("2026-11-18T11:56:00Z", now)).toBe("4 min ago");
    const period = { runs: 10, finished: 10, passed: 9, failed: 1, pass_rate: 0.9, median_duration_s: 60, cost_usd: null, costed_runs: 0 };
    expect(runsDelta({ ...period, runs: 12 }, period, 7, zh).text).toBe("▲ 2（对比上一周）");
  });
});

describe("the English base", () => {
  it("has no empty strings", () => {
    expect(Object.entries(en).filter(([, text]) => !text.trim())).toEqual([]);
  });
});
