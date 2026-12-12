"""The default install stays lean: no ML runtimes, no hosted-gateway SDKs in core.

Heavy or optional packages either live in an extra or are not needed at all, and the
modules that used them import lazily so the core imports without them.
"""

import ast
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

# Packages that must never be core dependencies of the local-first install.
FORBIDDEN_CORE = {"torch", "transformers", "numba", "unstructured", "portkey-ai", "playwright-recaptcha", "inflection", "python-json-logger", "langchain-openai"}


def _name(requirement: str) -> str:
    for separator in ("[", ">", "<", "=", "!", "~", ";", " "):
        requirement = requirement.split(separator, 1)[0]
    return requirement.strip().lower()


def test_core_dependencies_exclude_heavy_and_hosted_only_packages() -> None:
    core = {_name(requirement) for requirement in PYPROJECT["project"]["dependencies"]}

    assert core.isdisjoint(FORBIDDEN_CORE), sorted(core & FORBIDDEN_CORE)


def test_api_and_sql_checks_work_in_the_default_install() -> None:
    # Header, json_path and save checks all go through JSONPath: without it a documented feature fails out of the box.
    core = {_name(requirement) for requirement in PYPROJECT["project"]["dependencies"]}

    assert "jsonpath-ng" in core


def test_the_security_scanner_is_an_external_tool_not_a_dependency() -> None:
    every = {_name(requirement) for requirement in PYPROJECT["project"]["dependencies"]}
    every |= {_name(requirement) for extra in PYPROJECT["project"].get("optional-dependencies", {}).values() for requirement in extra}

    assert not any("nuclei" in name for name in every)


def test_unstructured_is_never_imported_anywhere() -> None:
    offenders = [str(path.relative_to(ROOT)) for path in (ROOT / "testzeus_hercules").rglob("*.py") if "unstructured" in path.read_text(encoding="utf-8")]

    assert offenders == []


# Third-party browser-session SDKs are opt-in only: a user installs them by name, never through the default install,
# another extra or the Docker image, so a future problem in one of them reaches only the people who chose it.
OPT_IN_ONLY = {"webrouter": "web_router"}


@pytest.mark.parametrize("package", sorted(OPT_IN_ONLY))
def test_an_opt_in_package_is_only_in_its_own_extra(package: str) -> None:
    core = {_name(requirement) for requirement in PYPROJECT["project"]["dependencies"]}
    holders = {extra for extra, requirements in PYPROJECT["project"].get("optional-dependencies", {}).items() if package in {_name(requirement) for requirement in requirements}}

    assert package not in core
    assert holders == {package}


@pytest.mark.parametrize("package", sorted(OPT_IN_ONLY))
def test_the_docker_image_does_not_install_an_opt_in_package(package: str) -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "--all-extras" not in dockerfile
    assert f"--extra {package}" not in dockerfile and f"[{package}]" not in dockerfile


@pytest.mark.parametrize("module", sorted(OPT_IN_ONLY.values()))
def test_hercules_never_imports_an_opt_in_package_itself(module: str) -> None:
    # Only the exported project's conftest (text Hercules writes, not code it runs) imports it.
    offenders = []
    for path in (ROOT / "testzeus_hercules").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            if any(name == module or name.startswith(f"{module}.") for name in names):
                offenders.append(str(path.relative_to(ROOT)))

    assert offenders == []
