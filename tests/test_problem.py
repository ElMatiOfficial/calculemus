from __future__ import annotations

import json

import pytest

from calculemus.errors import ProblemError
from calculemus.problem import Problem, declaration_names, load_problem_dir, load_problems


def test_extracts_the_declaration_name():
    p = Problem(id="x", statement="theorem add_zero_eq (n : Nat) : n + 0 = n")
    assert p.name == "add_zero_eq"


def test_extracts_names_with_attributes_and_modifiers():
    p = Problem(id="x", statement="@[simp] private theorem foo' (n : Nat) : n = n")
    assert p.name == "foo'"


def test_a_statement_containing_a_proof_is_refused():
    with pytest.raises(ProblemError, match="proof-free"):
        Problem(id="x", statement="theorem a : True := trivial")


def test_a_statement_containing_sorry_is_refused():
    with pytest.raises(ProblemError, match="sorry"):
        Problem(id="x", statement="theorem a : sorry = sorry")


def test_anonymous_examples_are_refused():
    with pytest.raises(ProblemError, match="theorem"):
        Problem(id="x", statement="example : True")


def test_assemble_contains_the_statement_verbatim(problem):
    source = problem.assemble("by simp")
    assert problem.statement in source


def test_assemble_appends_the_axiom_check(problem):
    assert "#print axioms _root_.add_zero_eq" in problem.assemble("by simp")


def test_assemble_indents_the_proof_body(problem):
    source = problem.assemble("by\n  simp\n  ring")
    assert "  by\n    simp\n    ring" in source


def test_assemble_is_stable_under_the_models_own_indentation(problem):
    a = problem.assemble("by\n  simp")
    b = problem.assemble("  by\n    simp")
    assert a == b


def test_an_empty_proof_produces_something_the_audit_will_reject(problem):
    source = problem.assemble("   \n")
    assert "sorry" in source


def test_fingerprint_covers_the_preamble_not_just_the_statement():
    statement = "theorem a : MyProp"
    honest = Problem(id="x", statement=statement, preamble="import Mathlib")
    rigged = Problem(id="x", statement=statement, preamble="import Mathlib\ndef MyProp := True")
    assert honest.statement_sha256 == rigged.statement_sha256
    assert honest.fingerprint != rigged.fingerprint


def test_load_problems_from_a_json_list(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(
        json.dumps(
            [
                {"id": "a", "statement": "theorem a : True"},
                {"id": "b", "statement": "theorem b : True", "tags": ["easy"]},
            ]
        ),
        encoding="utf-8",
    )
    problems = load_problems(path)
    assert [p.id for p in problems] == ["a", "b"]
    assert problems[1].tags == ("easy",)


def test_load_problems_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(
        json.dumps(
            [
                {"id": "a", "statement": "theorem a : True"},
                {"id": "a", "statement": "theorem b : True"},
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ProblemError, match="duplicate"):
        load_problems(path)


def test_load_problems_rejects_unknown_fields(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(
        json.dumps([{"id": "a", "statement": "theorem a : True", "proof": "trivial"}]),
        encoding="utf-8",
    )
    with pytest.raises(ProblemError, match="unknown problem fields"):
        load_problems(path)


def test_load_problems_reports_malformed_json_with_location(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text('[{"id": "a",}]', encoding="utf-8")

    with pytest.raises(ProblemError, match=r"broken\.json:1:\d+: invalid JSON"):
        load_problems(path)


def test_load_problems_rejects_non_object_items(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text('["not a problem"]', encoding="utf-8")

    with pytest.raises(ProblemError, match="must be a JSON object"):
        load_problems(path)


def test_pretty_json_with_nested_metadata_is_not_mistaken_for_json_lines(tmp_path):
    path = tmp_path / "pretty.json"
    path.write_text(
        json.dumps(
            {
                "id": "a",
                "statement": "theorem a : True",
                "metadata": {"difficulty": "easy"},
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (problem,) = load_problems(path)
    assert problem.metadata == {"difficulty": "easy"}


def test_problem_directory_rejects_duplicate_ids_across_files(tmp_path):
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    first.write_text(
        json.dumps({"id": "same", "statement": "theorem a : True"}),
        encoding="utf-8",
    )
    second.write_text(
        json.dumps({"id": "same", "statement": "theorem b : True"}),
        encoding="utf-8",
    )

    with pytest.raises(ProblemError, match="duplicate problem id 'same'"):
        load_problem_dir(tmp_path)


def test_qualified_name_includes_open_namespace():
    problem = Problem(
        id="namespaced",
        statement="theorem bar : True",
        preamble="import Mathlib\nnamespace Foo",
    )

    assert problem.qualified_name == "Foo.bar"
    assert "#print axioms _root_.Foo.bar" in problem.assemble("by trivial")


def test_declaration_scanner_handles_unnamed_sections_without_eating_the_next_line():
    source = (
        "section\ntheorem inside : True := by trivial\nend\ntheorem outside : True := by trivial\n"
    )
    assert declaration_names(source) == ["inside", "outside"]


def test_unnamed_end_does_not_consume_the_following_declaration():
    source = (
        "namespace Foo\n"
        "theorem inside : True := by trivial\n"
        "end\n"
        "theorem outside : True := by trivial\n"
    )
    assert declaration_names(source) == ["Foo.inside", "outside"]


def test_mutual_end_does_not_close_the_surrounding_namespace():
    source = (
        "namespace Foo\n"
        "mutual\n"
        "theorem first : True := by trivial\n"
        "theorem second : True := by trivial\n"
        "end\n"
        "theorem after : True := by trivial\n"
        "end Foo\n"
    )
    assert declaration_names(source) == ["Foo.first", "Foo.second", "Foo.after"]


@pytest.mark.parametrize(
    "payload",
    [
        {"id": "missing"},
        {"id": "x", "statement": 42},
        {"id": "x", "statement": "theorem x : True", "tags": "easy"},
        {"id": "x", "statement": "theorem x : True", "metadata": []},
    ],
)
def test_invalid_problem_shapes_are_reported_as_problem_errors(payload):
    with pytest.raises(ProblemError):
        Problem.from_dict(payload)
