import { describe, expect, it } from "vitest";
import { EMPTY_START, eventLine, leverLabel, missionLabel, quickDecisions, severityText, specFromForm, stateLabel } from "./explore";
import { translator } from "./i18n";

describe("explore helpers in Simplified Chinese", () => {
  const zh = translator("zh-CN");

  it("names missions, levers and states, and keeps unknown ids as they are", () => {
    expect(missionLabel("p1")).toBe("P1 hunt");
    expect(missionLabel("p1", zh)).toBe("P1 缺陷搜寻");
    expect(missionLabel("custom", zh)).toBe("custom");
    expect(leverLabel("inputs", zh)).toBe("输入");
    expect(stateLabel("confirmed", zh)).toBe("已确认");
    expect(stateLabel("odd_state", zh)).toBe("odd_state");
  });

  it("translates decisions, form errors, severities and feed lines, never the finding's own text", () => {
    expect(quickDecisions("new", zh)[0]).toMatchObject({ label: "确有缺陷", state: "confirmed" });
    expect(specFromForm(EMPTY_START, zh)).toEqual({ error: "请填写应用的基础 URL" });
    expect(severityText({ severity: null, proposed_severity: "P2" }, zh).label).toBe("P2（建议）");
    expect(eventLine({ seq: 1, kind: "clue", data: { title: "POST /profile returned 500" }, at: 0 }, zh)?.text).toBe("线索：POST /profile returned 500");
  });
});
