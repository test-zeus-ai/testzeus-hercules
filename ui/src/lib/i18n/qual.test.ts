import { describe, expect, it } from "vitest";
import { statusText, type HttpCall } from "../apiCalls";
import { classificationLabel, formatValue, impactLabel, thresholdLabel } from "../quality";
import { severityLabel } from "../security";
import { translator } from "./translate";

const zh = translator("zh-CN");

describe("quality, security and API call labels", () => {
  it("stay English by default", () => {
    expect(impactLabel("serious")).toBe("Serious");
    expect(thresholdLabel("moderate")).toBe("moderate or worse");
    expect(severityLabel("high")).toBe("High");
    expect(classificationLabel("layout_break")).toBe("Layout break");
  });

  it("follow the chosen language, leaving unknown values from the data as they are", () => {
    expect(impactLabel("serious", zh)).toBe("较严重");
    expect(thresholdLabel("moderate", zh)).toBe("中等及以上级别");
    expect(severityLabel("high", zh)).toBe("高");
    expect(classificationLabel("layout_break", zh)).toBe("布局错乱");
    expect(classificationLabel("odd_label", zh)).toBe("odd label");
    expect(formatValue([true, 2], zh)).toBe("是, 2");
    expect(statusText({ error: "timeout", response: null } as unknown as HttpCall, zh)).toBe("无响应");
  });
});
