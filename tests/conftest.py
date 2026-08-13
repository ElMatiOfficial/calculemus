"""Fixtures that let the whole pipeline be tested without a Lean toolchain.

The workspace is a directory that merely *looks* like a built Lake project, and
the subprocess call is injected. That keeps CI honest: the parsing, auditing
and looping logic is exercised on every push, and the tests that genuinely need
Lean are marked `lean` and skipped when it is absent.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from calculemus.config import Config
from calculemus.lean.runner import LeanRunner, ProcessResult
from calculemus.problem import Problem


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    build_lib = ws / ".lake" / "packages" / "mathlib" / ".lake" / "build" / "lib"
    build_lib.mkdir(parents=True)
    (build_lib / "Mathlib.olean").write_bytes(b"")
    (ws / "lakefile.toml").write_text('name = "ws"\n', encoding="utf-8")
    (ws / "lean-toolchain").write_text("leanprover/lean4:v4.24.0\n", encoding="utf-8")
    (ws / "lake-manifest.json").write_text(
        json.dumps(
            {
                "packages": [
                    {
                        "name": "mathlib",
                        "rev": "0123456789abcdef0123456789abcdef01234567",
                        "url": "https://github.com/leanprover-community/mathlib4",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return ws


@pytest.fixture
def config(workspace: Path, tmp_path: Path) -> Config:
    # `lake` points at the Python interpreter purely so `shutil.which` succeeds;
    # nothing is ever executed, because the subprocess call is injected.
    return Config(
        workspace=workspace,
        ledger_path=tmp_path / "ledger" / "certificates.jsonl",
        lake=sys.executable,
        lean_timeout_s=30.0,
    )


def fake_process(
    stdout: str = "", stderr: str = "", exit_code: int = 0, timed_out: bool = False
):
    """A subprocess runner that always returns the same canned result."""

    def _run(cmd: Sequence[str], cwd: Path, timeout: float) -> ProcessResult:
        return ProcessResult(
            exit_code=exit_code, stdout=stdout, stderr=stderr, timed_out=timed_out
        )

    return _run


def scripted_process(results: Sequence[ProcessResult]):
    """A subprocess runner that returns each result in turn.

    Used to drive the repair loop: attempt 1 fails, attempt 2 succeeds.
    """
    remaining = list(results)

    def _run(cmd: Sequence[str], cwd: Path, timeout: float) -> ProcessResult:
        if not remaining:
            raise AssertionError("the pipeline compiled more times than the test scripted")
        return remaining.pop(0)

    return _run


@pytest.fixture
def runner(config: Config) -> LeanRunner:
    return LeanRunner(config, subprocess_runner=fake_process())


@pytest.fixture
def problem() -> Problem:
    return Problem(
        id="add_zero",
        statement="theorem add_zero_eq (n : Nat) : n + 0 = n",
        informal="Adding zero to a natural number leaves it unchanged.",
    )
