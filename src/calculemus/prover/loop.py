"""The engine of reason: draft → compile → audit → repair.

The loop is small on purpose. Everything that decides whether a proof counts
lives in `audit/`; this file only decides what to try next.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from ..audit.certificate import Auditor, Certificate, Verdict
from ..config import Config
from ..errors import ProviderError
from ..lean.runner import LeanRunner
from ..problem import Problem
from ..providers.base import Message, Provider
from .prompts import SYSTEM_PROMPT, extract_proof, initial_prompt, repair_prompt


@dataclass(frozen=True)
class Attempt:
    index: int
    proof: str
    certificate: Certificate
    raw_response: str = ""
    candidate: int = 1

    @property
    def certified(self) -> bool:
        return self.certificate.certified


@dataclass(frozen=True)
class ProofRun:
    problem_id: str
    certificate: Certificate
    attempts: tuple[Attempt, ...] = ()
    duration_s: float = 0.0
    candidates_used: int = 1
    total_attempts: int = 0
    metadata: dict[str, object] = field(default_factory=dict)

    @property
    def certified(self) -> bool:
        return self.certificate.certified

    def report(self) -> str:
        head = self.certificate.report()
        attempts = self.total_attempts or len(self.attempts)
        tail = (
            f"  {attempts} attempt(s) across {self.candidates_used} "
            f"candidate(s) in {self.duration_s:.1f}s"
        )
        return f"{head}\n{tail}"


def _provider_error_certificate(problem: Problem, message: str) -> Certificate:
    """A run that never reached the compiler still deserves an honest record."""
    return Certificate(
        verdict=Verdict.FAILED,
        problem_id=problem.id,
        statement=problem.statement,
        statement_sha256=problem.statement_sha256,
        fingerprint=problem.fingerprint,
        informal=problem.informal,
        reasons=(f"the model backend failed: {message}",),
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


#: Ranking used to pick the best of several candidate chains.
_VERDICT_RANK = {Verdict.CERTIFIED: 0, Verdict.REJECTED: 1, Verdict.FAILED: 2}


class Prover:
    """Runs the repair loop for a single problem."""

    def __init__(
        self,
        *,
        config: Config,
        runner: LeanRunner,
        provider: Provider,
        auditor: Auditor | None = None,
    ) -> None:
        self.config = config
        self.runner = runner
        self.provider = provider
        self.auditor = auditor or Auditor(config)

    def prove(
        self,
        problem: Problem,
        *,
        on_attempt: Callable[[Attempt], None] | None = None,
    ) -> ProofRun:
        started = time.monotonic()
        best: ProofRun | None = None
        total_attempts = 0
        candidates_used = 0

        for candidate in range(1, max(1, self.config.candidates) + 1):
            candidates_used = candidate
            run = self._one_chain(
                problem,
                candidate=candidate,
                on_attempt=on_attempt,
            )
            total_attempts += len(run.attempts)
            if run.certified:
                return _with_totals(
                    run,
                    duration_s=time.monotonic() - started,
                    candidates_used=candidates_used,
                    total_attempts=total_attempts,
                )
            if best is None or _better(run, best):
                best = run

        assert best is not None
        return _with_totals(
            best,
            duration_s=time.monotonic() - started,
            candidates_used=candidates_used,
            total_attempts=total_attempts,
        )

    def _one_chain(
        self,
        problem: Problem,
        *,
        candidate: int,
        on_attempt: Callable[[Attempt], None] | None,
    ) -> ProofRun:
        messages: list[Message] = [Message("user", initial_prompt(problem, candidate=candidate))]
        attempts: list[Attempt] = []
        certificate: Certificate | None = None

        for index in range(1, max(1, self.config.max_attempts) + 1):
            try:
                raw = self.provider.complete(
                    system=SYSTEM_PROMPT,
                    messages=messages,
                    max_tokens=16000,
                )
            except ProviderError as exc:
                certificate = _provider_error_certificate(problem, str(exc))
                break

            proof = extract_proof(raw)
            source = problem.assemble(proof)
            result = self.runner.compile(source, stem=problem.id)
            certificate = self.auditor.audit(
                result,
                problem=problem,
                proof=proof,
                attempts=index,
                provider=getattr(self.provider, "name", ""),
                model=getattr(self.provider, "model", ""),
            )

            attempt = Attempt(
                index=index,
                proof=proof,
                certificate=certificate,
                raw_response=raw,
                candidate=candidate,
            )
            attempts.append(attempt)
            if on_attempt is not None:
                on_attempt(attempt)

            if certificate.certified:
                break

            messages.append(Message("assistant", raw))
            messages.append(Message("user", repair_prompt(certificate, result)))

        assert certificate is not None
        return ProofRun(
            problem_id=problem.id,
            certificate=certificate,
            attempts=tuple(attempts),
            total_attempts=len(attempts),
        )


def _with_totals(
    run: ProofRun,
    *,
    duration_s: float,
    candidates_used: int,
    total_attempts: int,
) -> ProofRun:
    return ProofRun(
        problem_id=run.problem_id,
        certificate=replace(
            run.certificate,
            attempts=total_attempts,
            candidates=candidates_used,
            duration_s=duration_s,
        ),
        attempts=run.attempts,
        duration_s=duration_s,
        candidates_used=candidates_used,
        total_attempts=total_attempts,
        metadata=run.metadata,
    )


def _better(candidate: ProofRun, incumbent: ProofRun) -> bool:
    """Prefer a stronger verdict; break ties on fewer attempts."""
    left = (
        _VERDICT_RANK[candidate.certificate.verdict],
        not bool(candidate.certificate.source),
        len(candidate.attempts),
    )
    right = (
        _VERDICT_RANK[incumbent.certificate.verdict],
        not bool(incumbent.certificate.source),
        len(incumbent.attempts),
    )
    return left < right
