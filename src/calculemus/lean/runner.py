"""Running the Lean compiler over a candidate proof.

The subprocess call is injected rather than hard-wired, so the whole
verify/audit path can be exercised in CI on a machine with no Lean toolchain —
which is also how the regression test for "a file containing `sorry` exits 0"
is kept honest.
"""

from __future__ import annotations

import os
import subprocess
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Config
from ..errors import ToolchainError, WorkspaceError
from .diagnostics import Diagnostic, Severity, parse_diagnostics
from .workspace import Toolchain, workspace_status


@dataclass(frozen=True)
class ProcessResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


SubprocessRunner = Callable[[Sequence[str], Path, float], ProcessResult]


def real_subprocess(cmd: Sequence[str], cwd: Path, timeout: float) -> ProcessResult:
    """Run `cmd` in `cwd`, decoding as UTF-8.

    `encoding`/`errors` are not optional here: Lean emits mathematical unicode
    (ℕ, ⊢, ≤) in goal states, and on Windows the default console codepage
    raises UnicodeDecodeError on the first goal it prints.
    """
    try:
        completed = subprocess.run(
            list(cmd),
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env={**os.environ, "LEAN_ABORT_ON_PANIC": "1"},
        )
    except subprocess.TimeoutExpired as exc:
        return ProcessResult(
            exit_code=-1,
            stdout=_as_text(exc.stdout),
            stderr=_as_text(exc.stderr),
            timed_out=True,
        )
    except FileNotFoundError as exc:  # pragma: no cover - environment dependent
        raise ToolchainError(
            f"could not execute {cmd[0]!r}: {exc}. Is the Lean toolchain installed?"
        ) from exc
    return ProcessResult(
        exit_code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )


def _as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


@dataclass(frozen=True)
class CompileResult:
    """What the compiler said about one candidate file.

    `ok` means *the compiler exited cleanly*, nothing more. A file whose proof
    is `by sorry` produces ok=True with a warning. Deciding whether that counts
    as a proof is the audit layer's job, and keeping the two concepts in
    separate types is what stops the confusion from spreading.
    """

    ok: bool
    exit_code: int
    source: str
    diagnostics: tuple[Diagnostic, ...] = ()
    stdout: str = ""
    stderr: str = ""
    duration_s: float = 0.0
    timed_out: bool = False
    path: str = ""
    toolchain: Toolchain = field(default_factory=Toolchain)

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity is Severity.ERROR)

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity is Severity.WARNING)

    @property
    def infos(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity is Severity.INFO)

    @property
    def used_sorry(self) -> bool:
        return any(d.is_sorry_warning for d in self.diagnostics)

    def annotated_source(self) -> str:
        """Source with line numbers, so error positions mean something."""
        width = len(str(max(1, self.source.count("\n") + 1)))
        return "\n".join(
            f"{i:>{width}} | {line}"
            for i, line in enumerate(self.source.splitlines(), start=1)
        )

    def feedback(self, *, max_items: int = 8) -> str:
        """Compact failure description handed back to the model for repair."""
        if self.timed_out:
            return (
                "The compiler timed out. The proof is probably looping or the "
                "search is too expensive. Try a shorter, more explicit proof."
            )
        items = self.errors or self.warnings
        if not items:
            return "The compiler reported no diagnostics."
        lines = [d.format() for d in items[:max_items]]
        if len(items) > max_items:
            lines.append(f"... and {len(items) - max_items} more")
        return "\n".join(lines)


class LeanRunner:
    """Compiles Lean source inside a Lake workspace."""

    def __init__(
        self,
        config: Config,
        *,
        subprocess_runner: SubprocessRunner | None = None,
    ) -> None:
        self.config = config
        self._run = subprocess_runner or real_subprocess

    def available(self) -> bool:
        return workspace_status(self.config).ready

    def toolchain(self) -> Toolchain:
        return workspace_status(self.config).toolchain

    def require_ready(self) -> None:
        status = workspace_status(self.config)
        if not status.ready:
            raise WorkspaceError(
                "Lean workspace is not ready:\n  - "
                + "\n  - ".join(status.problems())
                + "\n\nRun `calculemus bootstrap` to see the setup commands."
            )

    def compile(self, source: str, *, stem: str = "", keep: bool = False) -> CompileResult:
        """Write `source` into the workspace and compile it.

        The file must live inside the workspace so that `lake env` resolves
        `import Mathlib` exactly as it would for any other file in the project.
        """
        self.require_ready()
        scratch = self.config.scratch_dir
        scratch.mkdir(parents=True, exist_ok=True)

        safe_stem = "".join(c for c in stem if c.isalnum() or c in "_") or "Candidate"
        path = scratch / f"{safe_stem}_{uuid.uuid4().hex[:8]}.lean"
        path.write_text(source, encoding="utf-8")

        cmd = [self.config.lake, "env", "lean", str(path)]
        started = time.monotonic()
        try:
            proc = self._run(cmd, self.config.workspace, self.config.lean_timeout_s)
        finally:
            if not keep:
                path.unlink(missing_ok=True)
        duration = time.monotonic() - started

        diagnostics = tuple(parse_diagnostics(proc.stdout + "\n" + proc.stderr))
        has_error = any(d.severity is Severity.ERROR for d in diagnostics)
        ok = proc.exit_code == 0 and not has_error and not proc.timed_out

        return CompileResult(
            ok=ok,
            exit_code=proc.exit_code,
            source=source,
            diagnostics=diagnostics,
            stdout=proc.stdout,
            stderr=proc.stderr,
            duration_s=duration,
            timed_out=proc.timed_out,
            path=str(path),
            toolchain=self.toolchain(),
        )
