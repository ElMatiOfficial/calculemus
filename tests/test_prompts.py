from __future__ import annotations

from calculemus.prover.prompts import extract_proof, initial_prompt


def test_extracts_a_fenced_lean_block():
    text = "Here you go:\n\n```lean\nby simp\n```\n\nHope that helps!"
    assert extract_proof(text) == "by simp"


def test_extracts_an_unlabelled_fence():
    assert extract_proof("```\nby simp\n```") == "by simp"


def test_strips_an_echoed_declaration():
    """Models often return the whole theorem. Only the proof may survive."""
    text = "```lean\ntheorem add_zero_eq (n : Nat) : n + 0 = n := by\n  simp\n```"
    assert extract_proof(text) == "by\n  simp"


def test_strips_imports_the_model_added():
    text = "```lean\nimport Mathlib\n\ntheorem a : True := by trivial\n```"
    assert extract_proof(text) == "by trivial"


def test_handles_a_bare_response_with_no_fence():
    assert extract_proof("by\n  ring") == "by\n  ring"


def test_multiline_tactic_blocks_survive_intact():
    text = "```lean\nby\n  intro h\n  cases h with\n  | inl a => exact a\n```"
    assert extract_proof(text) == "by\n  intro h\n  cases h with\n  | inl a => exact a"


def test_initial_prompt_includes_statement_and_informal(problem):
    prompt = initial_prompt(problem)
    assert problem.statement in prompt
    assert problem.informal in prompt
    assert "only the proof body" in prompt


def test_later_candidates_receive_a_diversification_instruction(problem):
    first = initial_prompt(problem, candidate=1)
    second = initial_prompt(problem, candidate=2)
    assert "independent candidate" not in first
    assert "independent candidate 2" in second
    assert "different proof strategy" in second
