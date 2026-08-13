"""Opt-in checks against an actual Lean/Mathlib workspace."""

from __future__ import annotations

import os

import pytest

from calculemus.audit.certificate import Auditor, Verdict
from calculemus.config import Config
from calculemus.lean.runner import LeanRunner
from calculemus.problem import Problem


@pytest.mark.lean
def test_real_lean_accepts_a_proof_and_rejects_sorry():
    config = Config.from_env()
    runner = LeanRunner(config)
    if not runner.available():
        if os.environ.get("CALCULEMUS_REQUIRE_LEAN_INTEGRATION") == "1":
            pytest.fail("the required Lean/Mathlib workspace is not ready")
        pytest.skip("a built Lean/Mathlib workspace is not configured")

    problem = Problem(
        id="real_lean_smoke",
        statement="theorem calculemus_real_smoke (n : Nat) : n + 0 = n",
    )

    clean_result = runner.compile(problem.assemble("by simp"), stem=problem.id)
    clean = Auditor(config).audit(clean_result, problem=problem, proof="by simp")
    assert clean.verdict is Verdict.CERTIFIED, clean.report()
    assert clean.toolchain["lean_toolchain"]
    assert clean.toolchain["mathlib_rev"]

    incomplete_result = runner.compile(
        problem.assemble("by sorry"),
        stem=f"{problem.id}_sorry",
    )
    incomplete = Auditor(config).audit(
        incomplete_result,
        problem=problem,
        proof="by sorry",
    )
    assert incomplete.verdict is Verdict.REJECTED
    assert any("sorry" in reason for reason in incomplete.reasons)
