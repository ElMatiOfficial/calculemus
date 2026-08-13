"""Parsing `lake env lean` output into structured diagnostics.

Lean writes messages as::

    Foo.lean:12:34: error: unknown identifier 'bar'

with any number of continuation lines (goal states, expected/actual types)
until the next header. On Windows the file part contains a drive letter, so the
header pattern has to tolerate colons inside the path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "information"

    @classmethod
    def parse(cls, raw: str) -> Severity:
        raw = raw.strip().lower()
        if raw == "error":
            return cls.ERROR
        if raw == "warning":
            return cls.WARNING
        return cls.INFO


# Non-greedy file group so that `C:\work\Foo.lean:3:0: error: ...` splits at the
# *last* plausible position triple rather than the drive-letter colon.
_HEADER_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?P<col>\d+): "
    r"(?P<severity>error|warning|information|info): "
    r"(?P<message>.*)$"
)

# Messages Lake itself emits (missing package, build failure) carry no position.
_BARE_RE = re.compile(r"^(?P<severity>error|warning): (?P<message>.*)$")

_SORRY_RE = re.compile(r"declaration uses ['\u2018]sorry['\u2019]")


@dataclass(frozen=True)
class Diagnostic:
    severity: Severity
    message: str
    file: str = ""
    line: int = 0
    column: int = 0

    @property
    def is_error(self) -> bool:
        return self.severity is Severity.ERROR

    @property
    def is_sorry_warning(self) -> bool:
        """True for Lean's `declaration uses 'sorry'` warning.

        This is the warning that makes "the build passed" an unsafe proxy for
        "the theorem is proved": a file full of `sorry` exits with status 0.
        """
        return self.severity is Severity.WARNING and bool(_SORRY_RE.search(self.message))

    def format(self) -> str:
        where = f"{self.file}:{self.line}:{self.column}" if self.file else "<lake>"
        return f"{where}: {self.severity.value}: {self.message}"


def parse_diagnostics(output: str) -> list[Diagnostic]:
    """Turn raw compiler output into `Diagnostic`s, preserving multi-line bodies."""
    diagnostics: list[Diagnostic] = []
    current: dict[str, object] | None = None
    body: list[str] = []

    def flush() -> None:
        nonlocal current, body
        if current is None:
            return
        message = current["message"]
        assert isinstance(message, str)
        if body:
            message = (message + "\n" + "\n".join(body)).strip()
        diagnostics.append(
            Diagnostic(
                severity=current["severity"],  # type: ignore[arg-type]
                message=message,
                file=current["file"],  # type: ignore[arg-type]
                line=current["line"],  # type: ignore[arg-type]
                column=current["column"],  # type: ignore[arg-type]
            )
        )
        current = None
        body = []

    for raw_line in output.splitlines():
        header = _HEADER_RE.match(raw_line)
        if header:
            flush()
            current = {
                "severity": Severity.parse(header.group("severity")),
                "message": header.group("message"),
                "file": header.group("file"),
                "line": int(header.group("line")),
                "column": int(header.group("col")),
            }
            continue

        bare = _BARE_RE.match(raw_line)
        if bare:
            flush()
            current = {
                "severity": Severity.parse(bare.group("severity")),
                "message": bare.group("message"),
                "file": "",
                "line": 0,
                "column": 0,
            }
            continue

        if current is not None:
            body.append(raw_line)

    flush()
    return diagnostics
