"""Read one case file (``.json`` or ``.feature``) for a command; light to import, since the daemon reads cases with it too."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError

from testzeus_hercules.cases.gherkin import GherkinError, load_feature
from testzeus_hercules.cases.models import TestCase, placeholder_names, set_environment_names

__all__ = ["CaseLoadError", "brief", "load_case"]


class CaseLoadError(ValueError):
    """The case file cannot be read or is not a valid test case."""


def load_case(path: Path, *, envs_dir: Path | None = None, environment: str | None = None) -> TestCase:
    """Load a ``.json`` TestCase or compile a single-scenario ``.feature`` file; with ``envs_dir``, ``{{name}}``s that
    the saved environment (``environment``, else the case's own) defines are known names."""
    if envs_dir is None:
        return _load_case(path)
    from testzeus_hercules.daemon.cases import environment_data, environment_names

    set_environment_names(environment_names(envs_dir))
    with placeholder_names(set(environment_data(envs_dir, environment))):
        return _load_case(path)


def _load_case(path: Path) -> TestCase:
    if not path.is_file():
        raise CaseLoadError(f"case file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".feature":
        try:
            return load_feature(path)
        except (GherkinError, ValidationError) as exc:
            raise CaseLoadError(str(exc)) from None
    if suffix == ".json":
        try:
            return TestCase.model_validate_json(path.read_bytes())
        except (OSError, ValidationError) as exc:
            raise CaseLoadError(f"invalid test case in {path.name}: {brief(exc)}") from None
    raise CaseLoadError(f"unsupported case file {path.name!r}: use a .json test case or a .feature file")


def brief(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(part) for part in error['loc']) or '<root>'}: {error['msg']}" for error in exc.errors()[:5])
    return exc.__class__.__name__
