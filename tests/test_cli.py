from __future__ import annotations

import json

import pytest

from calculemus import cli
from calculemus.errors import CalculemusError
from calculemus.lean.diagnostics import Diagnostic, Severity
from calculemus.lean.runner import CompileResult


def test_verify_ignores_declarations_inside_comments():
    source = "-- theorem decoy : False\ntheorem actual : True := by trivial\n"
    prepared, declaration = cli._prepare_verification_source(source)

    assert declaration == "actual"
    assert prepared.endswith("#print axioms _root_.actual\n")


def test_verify_always_appends_its_own_axiom_check():
    source = (
        "theorem earlier : True := by trivial\n"
        "#print axioms earlier\n"
        "theorem target : True := by trivial\n"
    )
    prepared, declaration = cli._prepare_verification_source(source, declaration="target")

    assert declaration == "target"
    assert prepared.count("#print axioms") == 2
    assert prepared.endswith("#print axioms _root_.target\n")


def test_verify_requires_a_selection_for_multiple_declarations():
    source = "theorem first : True := by trivial\ntheorem second : True := by trivial\n"
    with pytest.raises(CalculemusError, match="--declaration"):
        cli._prepare_verification_source(source)


def test_verify_rejects_an_unknown_declaration_selection():
    source = "theorem actual : True := by trivial\n"
    with pytest.raises(CalculemusError, match="no theorem or lemma named"):
        cli._prepare_verification_source(source, declaration="missing")


def test_verify_qualifies_a_declaration_inside_a_namespace():
    source = "namespace Foo\ntheorem bar : True := by trivial\nend Foo\n"
    prepared, declaration = cli._prepare_verification_source(source)

    assert declaration == "Foo.bar"
    assert prepared.endswith("#print axioms _root_.Foo.bar\n")


def test_verify_requires_a_named_declaration():
    with pytest.raises(CalculemusError, match="no named theorem"):
        cli._prepare_verification_source("import Mathlib\n")


def test_verify_json_is_a_clean_json_document(tmp_path, monkeypatch, capsys):
    path = tmp_path / "proof.lean"
    path.write_text("theorem actual : True := by trivial\n", encoding="utf-8")

    class FakeRunner:
        def __init__(self, config):
            self.config = config

        def compile(self, source, *, stem=""):
            return CompileResult(
                ok=True,
                exit_code=0,
                source=source,
                stdout="'actual' does not depend on any axioms",
                diagnostics=(
                    Diagnostic(
                        severity=Severity.INFO,
                        message="'actual' does not depend on any axioms",
                        file=str(path),
                        line=3,
                        column=0,
                    ),
                ),
            )

    monkeypatch.setattr(cli, "LeanRunner", FakeRunner)
    exit_code = cli.main(["verify", str(path), "--json"])

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["verdict"] == "certified"
    assert payload["file"] == str(path)
    assert payload["declaration"] == "actual"


@pytest.mark.parametrize(
    "args",
    [
        ["verify", "proof.lean", "--timeout", "0"],
        ["verify", "proof.lean", "--timeout", "nan"],
        ["verify", "proof.lean", "--timeout", "inf"],
        ["prove", "problems.json", "--attempts", "-1"],
        ["prove", "problems.json", "--candidates", "0"],
    ],
)
def test_cli_rejects_non_positive_limits(args):
    with pytest.raises(SystemExit) as exc_info:
        cli.build_parser().parse_args(args)
    assert exc_info.value.code == 2


def test_cli_rejects_two_provider_sources():
    with pytest.raises(SystemExit) as exc_info:
        cli.build_parser().parse_args(
            [
                "prove",
                "problems.json",
                "--provider",
                "anthropic",
                "--replay",
                "responses.txt",
            ]
        )
    assert exc_info.value.code == 2
