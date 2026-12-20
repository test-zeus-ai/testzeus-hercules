import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { emptyForm, validateCaseForm } from "../lib/caseForm";
import { folderMoveError, newFolderError } from "../lib/caseTree";
import { I18nProvider, translator } from "../lib/i18n";
import { CaseForm } from "./CaseForm";

const zh = translator("zh-CN");

describe("the case form and its checks in Simplified Chinese", () => {
  it("labels the form and its buttons in Chinese, keeping what the tester typed", () => {
    const value = { ...emptyForm(), title: "Sign in works", steps: [{ action: "Click the Sign in button", expected: "" }] };
    render(
      <I18nProvider initial="zh-CN">
        <CaseForm value={value} errors={{}} onChange={() => undefined} />
      </I18nProvider>,
    );
    expect(screen.getByLabelText("标题")).toBeTruthy();
    expect(screen.getByRole("button", { name: "添加步骤" })).toBeTruthy();
    expect(screen.getByLabelText("第 1 步的操作")).toBeTruthy();
    expect(screen.getByDisplayValue("Click the Sign in button")).toBeTruthy();
    expect(screen.getByDisplayValue("Sign in works")).toBeTruthy();
  });

  it("writes validation messages in Chinese, and in English by default", () => {
    const value = { ...emptyForm(), steps: [] };
    expect(validateCaseForm(value, [], zh).steps).toBe("请至少添加一个步骤。");
    expect(validateCaseForm(value).steps).toBe("Add at least one step.");
    expect(newFolderError("", "", [], undefined, zh)).toBe("请输入名称。");
    expect(folderMoveError("a", "a", ["a"], zh)).toBe("就是此文件夹");
  });
});
