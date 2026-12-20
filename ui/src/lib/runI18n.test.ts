import { describe, expect, it } from "vitest";
import { decisionUsage, engineLabels } from "./format";
import { translator } from "./i18n";
import { editProblems, type Plan } from "./plan";
import { noteText, noticeText } from "./timeline";
import type { RunResult, RunView } from "./types";

const zh = translator("zh-CN");

describe("run detail helpers in Chinese", () => {
  it("reword the UI's own notices and notes, and keep the daemon's other text as written", () => {
    expect(noticeText("Approved", zh)).toBe("已批准");
    expect(noticeText("skip only applies while the run is paused", zh)).toBe("skip only applies while the run is paused");
    expect(noteText("runs again after step 3, whose field it depends on", zh)).toBe("将在其依赖字段所在的第 3 步之后再次运行");
    expect(noteText("security scan: 12 findings, 1 at high or above", zh)).toBe("安全扫描：12 个问题，其中 1 个达到 high 或以上");
    expect(noteText("security scan: 1 finding, 0 at high or above")).toBe("security scan: 1 finding, 0 at high or above");
    expect(noteText("a note from the case", zh)).toBe("a note from the case");
  });

  it("word the decider usage and a pending decider", () => {
    const result = { engines: { mode: "hybrid", jev_calls: 3 }, cost: { decision_tokens_est: null } } as unknown as Pick<RunResult, "engines" | "cost">;
    expect(decisionUsage(result)?.text).toBe("3 calls");
    expect(decisionUsage(result, zh)?.text).toBe("3 次调用");
    const running = { run_id: "r", status: "running", mode: "auto" } as unknown as RunView;
    expect(engineLabels(running, zh).decider).toBe("运行结束后报告");
  });

  it("word the plan edit problems", () => {
    const plan = { steps: [{ id: "1.1", step: 1, kind: "act", text: " ", criteria: [] }], source_steps: [{ number: 1, action: "x" }, { number: 2, action: "y" }] } as unknown as Plan;
    expect(editProblems(plan)).toEqual(["Plan step 1.1 needs a text.", "Step 2 has no plan step."]);
    expect(editProblems(plan, zh)).toEqual(["计划步骤 1.1 需要填写文本。", "第 2 步没有对应的计划步骤。"]);
  });
});
