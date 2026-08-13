"""The verdict rule — including the failure this project exists to catch."""

from __future__ import annotations

import pytest

from calculemus.audit.certificate import Auditor, Verdict
from calculemus.lean.runner import LeanRunner
from calculemus.problem import Problem

from .conftest import fake_process

CLEAN_AXIOMS = (
    "scratch/add_zero_1.lean:6:0: information: "
    "'add_zero_eq' depends on axioms: [propext, Classical.choice, Quot.sound]"
)


def audit(config, problem: Problem, proof: str, **process):
    runner = LeanRunner(config, subprocess_runner=fake_process(**process))
    result = runner.compile(problem.assemble(proof), stem=problem.id)
    return Auditor(config).audit(result, problem=problem, proof=proof)


def test_a_real_proof_is_certified(config, problem):
    certificate = audit(config, problem, "by simp", stdout=CLEAN_AXIOMS)
    assert certificate.verdict is Verdict.CERTIFIED
    assert certificate.certified
    assert certificate.axioms == ("propext", "Classical.choice", "Quot.sound")
    assert certificate.reasons == ()
    assert certificate.source_sha256


def test_sorry_compiles_cleanly_and_is_still_rejected(config, problem):
    """The headline case.

    A file whose proof is `sorry` exits 0 — Lean reports it as a *warning*.
    Any pipeline that trusts the exit code calls this a proof. This one must
    not, and it must say why twice over: the source-level rule and the kernel's
    own axiom report.
    """
    stdout = (
        "scratch/add_zero_1.lean:4:2: warning: declaration uses 'sorry'\n"
        "scratch/add_zero_1.lean:6:0: information: "
        "'add_zero_eq' depends on axioms: [propext, sorryAx]"
    )
    runner = LeanRunner(config, subprocess_runner=fake_process(stdout=stdout, exit_code=0))
    result = runner.compile(problem.assemble("by sorry"), stem=problem.id)

    # The compiler really is happy: this is the trap.
    assert result.ok is True
    assert result.exit_code == 0
    assert result.used_sorry

    certificate = Auditor(config).audit(result, problem=problem, proof="by sorry")
    assert certificate.verdict is Verdict.REJECTED
    assert not certificate.certified
    assert any("sorry" in reason for reason in certificate.reasons)
    assert any("sorryAx" in reason for reason in certificate.reasons)


def test_a_compile_error_is_a_failure_not_a_rejection(config, problem):
    stdout = "scratch/add_zero_1.lean:4:2: error: unknown tactic 'simpp'"
    certificate = audit(config, problem, "by simpp", stdout=stdout, exit_code=1)
    assert certificate.verdict is Verdict.FAILED
    assert "error" in certificate.reasons[0]


def test_a_timeout_is_a_failure(config, problem):
    certificate = audit(config, problem, "by decide", timed_out=True)
    assert certificate.verdict is Verdict.FAILED
    assert certificate.timed_out
    assert "timed out" in certificate.reasons[0]


def test_missing_axiom_report_blocks_certification(config, problem):
    """If `#print axioms` did not run, we do not know what the proof rests on."""
    certificate = audit(config, problem, "by simp", stdout="")
    assert certificate.verdict is Verdict.REJECTED
    assert any("axiom report" in reason for reason in certificate.reasons)


def test_non_standard_axioms_block_certification(config, problem):
    stdout = (
        "scratch/x.lean:6:0: information: "
        "'add_zero_eq' depends on axioms: [propext, myConvenientAxiom]"
    )
    certificate = audit(config, problem, "by simp", stdout=stdout)
    assert certificate.verdict is Verdict.REJECTED
    assert any("non-standard axioms" in reason for reason in certificate.reasons)


def test_native_decide_blocks_certification_by_default(config, problem):
    certificate = audit(config, problem, "by native_decide", stdout=CLEAN_AXIOMS)
    assert certificate.verdict is Verdict.REJECTED
    assert any("native_decide" in reason for reason in certificate.reasons)


def test_native_decide_can_be_certified_when_explicitly_allowed(config, problem):
    permissive = config.with_(allow_native_decide=True)
    stdout = (
        "scratch/x.lean:6:0: information: "
        "'add_zero_eq' depends on axioms: [propext, Lean.trustCompiler, "
        "add_zero_eq._native.native_decide.ax_1]"
    )
    certificate = audit(permissive, problem, "by native_decide", stdout=stdout)
    assert certificate.verdict is Verdict.CERTIFIED


def test_axiom_report_must_come_from_the_appended_check_line(config, problem):
    stdout = (
        "scratch/x.lean:1:0: information: "
        "'add_zero_eq' does not depend on any axioms\n"
        "scratch/x.lean:6:0: information: ordinary output"
    )
    certificate = audit(config, problem, "by simp", stdout=stdout)

    assert certificate.verdict is Verdict.REJECTED
    assert any("axiom report is missing" in reason for reason in certificate.reasons)


def test_a_file_missing_the_fixed_statement_is_rejected(config, problem):
    """Guards `calculemus verify`, which audits files this process did not build."""
    forged = (
        "import Mathlib\n\ntheorem add_zero_eq : True :=\n  trivial\n\n#print axioms add_zero_eq\n"
    )
    runner = LeanRunner(config, subprocess_runner=fake_process(stdout=CLEAN_AXIOMS))
    result = runner.compile(forged)
    certificate = Auditor(config).audit(result, problem=problem)
    assert certificate.verdict is Verdict.REJECTED
    assert any("theorem may have drifted" in reason for reason in certificate.reasons)


def test_the_fixed_statement_in_a_comment_cannot_certify_a_different_theorem(config, problem):
    forged = (
        f"-- {problem.statement}\n"
        "theorem add_zero_eq : True := by trivial\n\n"
        "#print axioms _root_.add_zero_eq\n"
    )
    stdout = "scratch/x.lean:4:0: information: 'add_zero_eq' does not depend on any axioms"
    result = LeanRunner(config, subprocess_runner=fake_process(stdout=stdout)).compile(forged)
    certificate = Auditor(config).audit(result, problem=problem, proof="by trivial")

    assert certificate.verdict is Verdict.REJECTED
    assert any("theorem may have drifted" in reason for reason in certificate.reasons)


def test_unstructured_compiler_failure_is_in_the_certificate(config, problem):
    certificate = audit(
        config,
        problem,
        "by simp",
        stdout="uncaught exception: compiler panic",
        exit_code=1,
    )
    assert certificate.verdict is Verdict.FAILED
    assert "compiler panic" in certificate.reasons[0]


def test_certificate_round_trips_through_json(config, problem):
    from calculemus.audit.certificate import Certificate

    original = audit(config, problem, "by simp", stdout=CLEAN_AXIOMS)
    restored = Certificate.from_dict(original.to_dict())
    assert restored.verdict is original.verdict
    assert restored.axioms == original.axioms
    assert restored.source_sha256 == original.source_sha256
    assert restored.statement == original.statement
    assert restored.allowed_axioms == tuple(sorted(config.allowed_axioms))
    assert not restored.allow_native_decide


def test_toolchain_is_recorded_so_the_result_is_reproducible(config, problem):
    certificate = audit(config, problem, "by simp", stdout=CLEAN_AXIOMS)
    assert certificate.toolchain["lean_toolchain"] == "leanprover/lean4:v4.24.0"
    assert certificate.toolchain["mathlib_rev"].startswith("0123456789")


@pytest.mark.parametrize(
    "proof",
    ["by\n  sorry", "by\n  admit", "by\n  exact sorryAx _"],
    ids=["sorry", "admit", "sorryAx"],
)
def test_every_spelling_of_giving_up_is_rejected(config, problem, proof):
    certificate = audit(config, problem, proof, stdout=CLEAN_AXIOMS)
    assert certificate.verdict is Verdict.REJECTED
