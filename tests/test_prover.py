"""The repair loop, driven end to end with no Lean and no network."""

from __future__ import annotations

from calculemus.audit.certificate import Verdict
from calculemus.lean.runner import LeanRunner, ProcessResult
from calculemus.prover import Prover
from calculemus.providers.replay import ReplayProvider

from .conftest import scripted_process

AXIOMS_OK = (
    "x.lean:6:0: information: "
    "'add_zero_eq' depends on axioms: [propext, Classical.choice, Quot.sound]"
)


def build(config, problem, responses, compiles):
    provider = ReplayProvider(responses)
    runner = LeanRunner(config, subprocess_runner=scripted_process(compiles))
    return provider, Prover(config=config, runner=runner, provider=provider)


def test_a_good_first_attempt_is_certified_immediately(config, problem):
    provider, prover = build(
        config,
        problem,
        ["```lean\nby simp\n```"],
        [ProcessResult(exit_code=0, stdout=AXIOMS_OK)],
    )
    run = prover.prove(problem)
    assert run.certified
    assert len(run.attempts) == 1
    assert provider.call_count == 1


def test_the_loop_repairs_a_failed_attempt(config, problem):
    """Attempt 1 does not compile; the error is fed back; attempt 2 is certified."""
    provider, prover = build(
        config,
        problem,
        ["```lean\nby simpp\n```", "```lean\nby simp\n```"],
        [
            ProcessResult(exit_code=1, stdout="x.lean:4:2: error: unknown tactic 'simpp'"),
            ProcessResult(exit_code=0, stdout=AXIOMS_OK),
        ],
    )
    run = prover.prove(problem)

    assert run.certified
    assert len(run.attempts) == 2
    assert run.attempts[0].certificate.verdict is Verdict.FAILED
    assert run.attempts[1].certificate.verdict is Verdict.CERTIFIED

    # The second call must carry the failure back to the model.
    _system, messages = provider.calls[1]
    assert len(messages) == 3
    assert "unknown tactic" in messages[-1].content
    assert messages[-1].role == "user"


def test_the_loop_stops_after_max_attempts(config, problem):
    failing = ProcessResult(exit_code=1, stdout="x.lean:4:2: error: nope")
    provider, prover = build(
        config.with_(max_attempts=3),
        problem,
        ["```lean\nby nope\n```"] * 3,
        [failing] * 3,
    )
    run = prover.prove(problem)
    assert not run.certified
    assert len(run.attempts) == 3
    assert provider.call_count == 3


def test_a_sorry_attempt_is_not_accepted_and_gets_told_why(config, problem):
    sorry_compile = ProcessResult(
        exit_code=0,
        stdout=(
            "x.lean:4:2: warning: declaration uses 'sorry'\n"
            "x.lean:6:0: information: 'add_zero_eq' depends on axioms: [propext, sorryAx]"
        ),
    )
    provider, prover = build(
        config,
        problem,
        ["```lean\nby sorry\n```", "```lean\nby simp\n```"],
        [sorry_compile, ProcessResult(exit_code=0, stdout=AXIOMS_OK)],
    )
    run = prover.prove(problem)

    assert run.attempts[0].certificate.verdict is Verdict.REJECTED
    _system, messages = provider.calls[1]
    assert "rejected by the audit" in messages[-1].content
    assert run.certified


def test_the_model_cannot_swap_in_an_easier_theorem(config, problem):
    """Statement lock: only the proof body survives extraction."""
    provider, prover = build(
        config,
        problem,
        ["```lean\ntheorem trivially_true : True := by trivial\n```"],
        [ProcessResult(exit_code=0, stdout=AXIOMS_OK)],
    )
    run = prover.prove(problem)
    source = run.certificate.source
    assert problem.statement in source
    assert "trivially_true" not in source
    assert run.certificate.proof == "by trivial"


def test_a_backend_failure_is_recorded_rather_than_crashing(config, problem):
    provider, prover = build(config, problem, [], [])
    run = prover.prove(problem)
    assert run.certificate.verdict is Verdict.FAILED
    assert "model backend failed" in run.certificate.reasons[0]


def test_multiple_candidates_are_tried_until_one_is_certified(config, problem):
    failing = ProcessResult(exit_code=1, stdout="x.lean:4:2: error: nope")
    provider, prover = build(
        config.with_(max_attempts=1, candidates=2),
        problem,
        ["```lean\nby nope\n```", "```lean\nby simp\n```"],
        [failing, ProcessResult(exit_code=0, stdout=AXIOMS_OK)],
    )
    run = prover.prove(problem)
    assert run.certified
    assert run.candidates_used == 2
    assert run.total_attempts == 2
    assert run.certificate.attempts == 2
    assert run.certificate.candidates == 2
    assert run.certificate.duration_s == run.duration_s


def test_failed_run_reports_all_candidates_and_attempts(config, problem):
    failing = ProcessResult(exit_code=1, stdout="x.lean:4:2: error: nope")
    provider, prover = build(
        config.with_(max_attempts=1, candidates=3),
        problem,
        ["```lean\nby nope\n```"] * 3,
        [failing] * 3,
    )
    run = prover.prove(problem)

    assert not run.certified
    assert run.candidates_used == 3
    assert run.total_attempts == 3
    assert "3 attempt(s) across 3 candidate(s)" in run.report()


def test_attempts_are_reported_as_they_happen(config, problem):
    seen = []
    provider, prover = build(
        config,
        problem,
        ["```lean\nby simp\n```"],
        [ProcessResult(exit_code=0, stdout=AXIOMS_OK)],
    )
    prover.prove(problem, on_attempt=seen.append)
    assert len(seen) == 1
    assert seen[0].index == 1
    assert seen[0].candidate == 1


def test_the_certificate_records_which_model_produced_the_proof(config, problem):
    provider, prover = build(
        config,
        problem,
        ["```lean\nby simp\n```"],
        [ProcessResult(exit_code=0, stdout=AXIOMS_OK)],
    )
    run = prover.prove(problem)
    assert run.certificate.provider == "replay"
    assert run.certificate.model == "replay"
    assert run.certificate.attempts == 1
