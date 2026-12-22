"""The TypeScript export checks themselves: they must catch a broken export, and never go missing unnoticed in CI."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.v2 import export_harness
from tests.v2.export_harness import compile_typescript, has_typescript, needs_typescript, typescript_errors

VALID = """\
import { test, expect } from "@playwright/test";

test("opens the shop", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Buy" })).toBeVisible();
});
"""


@needs_typescript
def test_a_valid_playwright_test_file_has_no_errors(tmp_path: Path) -> None:
    assert typescript_errors(VALID, tmp_path) == ""


@needs_typescript
@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ('"/");', '"/";', "TS1005"),  # a syntax error
        ("toBeVisible", "toBeVisibel", "TS2551"),  # an assertion Playwright does not have
        ('getByRole("button"', 'getByRole("knob"', "TS2345"),  # a role Playwright does not take
        ("{ page }", "{ pages }", "TS2339"),  # a fixture Playwright does not have
    ],
)
def test_a_broken_playwright_test_file_is_reported(old: str, new: str, error: str, tmp_path: Path) -> None:
    assert old in VALID
    assert error in typescript_errors(VALID.replace(old, new), tmp_path)


@needs_typescript
def test_a_syntax_error_is_not_compiled(tmp_path: Path) -> None:
    source = tmp_path / "broken.ts"
    source.write_text("const total: number = ;\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="TS1109"):
        compile_typescript(source)


def test_a_missing_compiler_skips_the_checks_unless_they_are_required(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_harness, "_TSC", tmp_path / "missing")
    monkeypatch.delenv("HERCULES_TEST_REQUIRE_TYPESCRIPT", raising=False)
    assert has_typescript() is False
    monkeypatch.setenv("HERCULES_TEST_REQUIRE_TYPESCRIPT", "1")
    with pytest.raises(RuntimeError, match="npm ci --ignore-scripts"):
        has_typescript()
