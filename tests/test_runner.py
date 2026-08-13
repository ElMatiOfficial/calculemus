from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from calculemus.errors import WorkspaceError
from calculemus.lean.runner import LeanRunner, ProcessResult
from calculemus.lean.workspace import bootstrap_commands, workspace_status

from .conftest import fake_process


def test_workspace_status_reports_ready(config):
    status = workspace_status(config)
    assert status.ready
    assert status.problems() == []


def test_workspace_status_explains_what_is_missing(config, tmp_path):
    broken = config.with_(workspace=tmp_path / "nowhere")
    status = workspace_status(broken)
    assert not status.ready
    assert any("does not exist" in p for p in status.problems())


def test_workspace_without_a_manifest_is_not_ready(config):
    (config.workspace / "lake-manifest.json").unlink()
    status = workspace_status(config)

    assert not status.ready
    assert any("lake-manifest.json" in p for p in status.problems())


def test_workspace_without_an_exact_mathlib_revision_is_not_ready(config):
    (config.workspace / "lake-manifest.json").write_text("{}", encoding="utf-8")
    status = workspace_status(config)

    assert not status.ready
    assert any("Mathlib revision" in p for p in status.problems())


@pytest.mark.parametrize("rev", [None, 42, "master", "v4.32.1", "abc123"])
def test_workspace_rejects_a_non_commit_mathlib_revision(config, rev):
    manifest = {
        "packages": [
            {
                "name": "mathlib",
                "inputRev": "master",
                "rev": rev,
                "url": "https://github.com/leanprover-community/mathlib4",
            }
        ]
    }
    (config.workspace / "lake-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    status = workspace_status(config)
    assert not status.ready
    assert not status.toolchain.mathlib_rev


def test_workspace_without_a_lean_toolchain_is_not_ready(config):
    (config.workspace / "lean-toolchain").unlink()
    status = workspace_status(config)

    assert not status.ready
    assert any("Lean version" in p for p in status.problems())


def test_compiling_without_a_workspace_raises(config, tmp_path):
    runner = LeanRunner(config.with_(workspace=tmp_path / "nowhere"))
    with pytest.raises(WorkspaceError, match="not ready"):
        runner.compile("theorem a : True := trivial")


def test_clean_compile_is_ok(config):
    runner = LeanRunner(config, subprocess_runner=fake_process())
    result = runner.compile("theorem a : True := trivial")
    assert result.ok
    assert result.exit_code == 0
    assert result.errors == ()


def test_error_diagnostics_make_it_not_ok(config):
    runner = LeanRunner(
        config,
        subprocess_runner=fake_process(stdout="a.lean:1:0: error: boom", exit_code=1),
    )
    result = runner.compile("theorem a : True := trivial")
    assert not result.ok
    assert len(result.errors) == 1


def test_a_zero_exit_with_an_error_diagnostic_is_still_not_ok(config):
    """Defensive: never let a stray exit code override what the compiler said."""
    runner = LeanRunner(
        config,
        subprocess_runner=fake_process(stdout="a.lean:1:0: error: boom", exit_code=0),
    )
    assert not runner.compile("theorem a : True := trivial").ok


def test_timeout_is_reported_and_not_ok(config):
    runner = LeanRunner(config, subprocess_runner=fake_process(timed_out=True))
    result = runner.compile("theorem a : True := by decide")
    assert result.timed_out
    assert not result.ok
    assert "timed out" in result.feedback()


def test_the_command_is_lake_lean_inside_the_workspace(config):
    seen: dict[str, object] = {}

    def spy(cmd, cwd, timeout):
        seen["cmd"] = list(cmd)
        seen["cwd"] = cwd
        seen["timeout"] = timeout
        return ProcessResult(exit_code=0)

    LeanRunner(config, subprocess_runner=spy).compile("theorem a : True := trivial")
    assert seen["cmd"][:2] == [config.lake, "lean"]
    assert seen["cwd"] == config.workspace
    assert seen["timeout"] == config.lean_timeout_s
    # The scratch file must live inside the workspace or `import Mathlib` will
    # not resolve the way it does for the rest of the project.
    assert str(config.workspace) in seen["cmd"][2]
    assert seen["cmd"][3:] == ["--", "-Ddebug.skipKernelTC=false", "--trust=0"]


def test_bootstrap_command_honours_explicit_mathlib_release(config, monkeypatch):
    monkeypatch.setenv("CALCULEMUS_MATHLIB_RELEASE", "v4.31.0")
    commands = bootstrap_commands(config)
    create_command = next(
        command for description, command in commands if "Lake project" in description
    )
    assert "mathlib4:v4.31.0" in create_command


def test_windows_bootstrap_commands_are_powershell_native(config):
    if os.name != "nt":
        pytest.skip("Windows command rendering")
    commands = bootstrap_commands(config)
    rendered = "\n".join(command for _, command in commands)
    assert "New-Item" in rendered
    assert "Push-Location" in rendered
    assert "mkdir -p" not in rendered


def test_scratch_files_are_cleaned_up(config):
    runner = LeanRunner(config, subprocess_runner=fake_process())
    result = runner.compile("theorem a : True := trivial", stem="probe")
    assert not (config.scratch_dir / result.path).exists()
    assert list(config.scratch_dir.glob("*.lean")) == []


def test_scratch_files_can_be_kept_for_debugging(config):
    runner = LeanRunner(config, subprocess_runner=fake_process())
    runner.compile("theorem a : True := trivial", stem="probe", keep=True)
    kept = list(config.scratch_dir.glob("probe_*.lean"))
    assert len(kept) == 1
    assert "theorem a" in kept[0].read_text(encoding="utf-8")


def test_long_problem_id_is_capped_to_a_portable_filename(config):
    result = LeanRunner(config, subprocess_runner=fake_process()).compile(
        "theorem a : True := trivial", stem="x" * 1000
    )
    assert len(Path(result.path).name) <= 80


def test_scratch_write_failure_is_reported_deliberately(config, monkeypatch):
    def fail_write(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", fail_write)
    with pytest.raises(WorkspaceError, match="could not write Lean scratch file"):
        LeanRunner(config, subprocess_runner=fake_process()).compile("theorem a : True := trivial")


def test_unstructured_compiler_failure_is_preserved_as_feedback(config):
    result = LeanRunner(
        config,
        subprocess_runner=fake_process(exit_code=1, stdout="uncaught exception: boom"),
    ).compile("theorem a : True := trivial")
    assert not result.ok
    assert "uncaught exception: boom" in result.feedback()


def test_the_toolchain_is_read_from_the_workspace(config):
    runner = LeanRunner(config, subprocess_runner=fake_process())
    toolchain = runner.compile("theorem a : True := trivial").toolchain
    assert toolchain.lean_toolchain == "leanprover/lean4:v4.24.0"
    assert toolchain.mathlib_rev.startswith("0123456789")


def test_annotated_source_is_line_numbered(config):
    runner = LeanRunner(config, subprocess_runner=fake_process())
    result = runner.compile("line one\nline two\n")
    annotated = result.annotated_source()
    assert "1 | line one" in annotated
    assert "2 | line two" in annotated
