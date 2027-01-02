"""Fixtures: the document a desktop run starts from and the approved text it must end with.

A case names a fixture by its alias. Two ship with Hercules; a project adds its own as
``.hercules/desktop/fixtures/<alias>.json``::

    {"before": "Status: Open\\n", "approved": "Status: Resolved\\n"}

The approved text is test data: the run never writes it to the document, and never gives it to the editor.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Annotated, Mapping

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError, field_validator

FIXTURE_DIR = Path("desktop") / "fixtures"
MAX_TEXT_CHARS = 20_000
_MAX_FILE_BYTES = 256 * 1024

DocumentText = Annotated[str, StringConstraints(min_length=1, max_length=MAX_TEXT_CHARS)]


class FixtureError(ValueError):
    """The fixture cannot be used; the message is safe to show."""


class Fixture(BaseModel):
    """A plain-text document before the run, and the approved text after it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    before: DocumentText
    approved: DocumentText

    @field_validator("before", "approved")
    @classmethod
    def _plain_lines(cls, value: str) -> str:
        if "\r" in value or "\x00" in value:
            raise ValueError("use \\n line endings and no NUL characters")
        if not value.endswith("\n"):
            raise ValueError("end the text with a newline")
        return value

    def digest(self, which: str) -> str:
        return hashlib.sha256(str(getattr(self, which)).encode("utf-8")).hexdigest()


_TICKET = "Ticket: TZ-1042\nStatus: Open\nOwner: Support\n"
BUILTIN: Mapping[str, Fixture] = {
    "ticket": Fixture(before=_TICKET, approved="Ticket: TZ-1042\nStatus: Resolved\nOwner: Support\n"),
    "ticket-handover": Fixture(before=_TICKET, approved=_TICKET + "Handover: Zoë → Support ✓\n"),
}


def load_fixture(alias: str, project_hercules_dir: Path) -> Fixture:
    """The fixture ``alias``: one of Hercules' own, else the project's file."""
    if alias in BUILTIN:
        return BUILTIN[alias]
    path = project_hercules_dir / FIXTURE_DIR / f"{alias}.json"
    if path.is_symlink() or not path.is_file():
        raise FixtureError(f"unknown desktop fixture {alias!r}: use one of {', '.join(sorted(BUILTIN))}, or add {FIXTURE_DIR.as_posix()}/{alias}.json under .hercules")
    try:
        if path.stat().st_size > _MAX_FILE_BYTES:
            raise FixtureError(f"desktop fixture {alias!r} is too large")
        return Fixture.model_validate_json(path.read_bytes())
    except OSError as exc:
        raise FixtureError(f"desktop fixture {alias!r} cannot be read ({type(exc).__name__})") from None
    except ValidationError as exc:
        problem = "; ".join(f"{'.'.join(str(part) for part in error['loc']) or '<root>'}: {error['msg']}" for error in exc.errors()[:3])
        raise FixtureError(f"desktop fixture {alias!r} is not valid ({problem})") from None
