"""Turning a compile result into a certificate — or a refusal.

The verdict rule, in one sentence: a proof is certified only if the compiler
accepted it, no static rule fired, the kernel's own axiom report exists and
lists nothing outside the standard three, and the statement in the file is
byte-identical to the one a human fixed in advance.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from .._version import CERTIFICATE_SCHEMA_VERSION, __version__
from ..config import Config
from ..lean.runner import CompileResult
from ..problem import Problem
from .axioms import AxiomReport, parse_axiom_report
from .rules import RuleSeverity, Violation, check_source


class Verdict(str, Enum):
    #: Compiler accepted it and every audit check passed.
    CERTIFIED = "certified"
    #: The compiler rejected it (errors, or a timeout). No claim is made.
    FAILED = "failed"
    #: It compiled, but the audit refuses to call it a proof.
    REJECTED = "rejected"

    @property
    def marker(self) -> str:
        # ASCII on purpose: this gets printed to Windows consoles running
        # legacy code pages, where a fancy checkmark raises UnicodeEncodeError.
        return {"certified": "PASS", "failed": "FAIL", "rejected": "REJECT"}[self.value]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Certificate:
    """An auditable record of one verification attempt."""

    verdict: Verdict
    problem_id: str = ""
    statement: str = ""
    statement_sha256: str = ""
    fingerprint: str = ""
    informal: str = ""
    proof: str = ""
    source: str = ""
    source_sha256: str = ""
    compiled: bool = False
    timed_out: bool = False
    axioms: tuple[str, ...] = ()
    axiom_report_found: bool = False
    violations: tuple[Violation, ...] = ()
    reasons: tuple[str, ...] = ()
    toolchain: dict[str, Any] = field(default_factory=dict)
    duration_s: float = 0.0
    attempts: int = 0
    provider: str = ""
    model: str = ""
    created_at: str = ""
    schema_version: int = CERTIFICATE_SCHEMA_VERSION
    calculemus_version: str = __version__

    @property
    def certified(self) -> bool:
        return self.verdict is Verdict.CERTIFIED

    def summary(self) -> str:
        head = f"{self.verdict.marker:<6} {self.problem_id or '<file>'}"
        if self.certified:
            axioms = ", ".join(self.axioms) if self.axioms else "none"
            return f"{head}  [axioms: {axioms}]"
        if self.reasons:
            return f"{head}  {self.reasons[0]}"
        return head

    def report(self) -> str:
        """Full human-readable explanation of the verdict."""
        lines = [self.summary()]
        if len(self.reasons) > 1:
            lines += [f"  - {reason}" for reason in self.reasons[1:]]
        warnings = [v for v in self.violations if not v.is_fatal]
        if warnings:
            lines.append("  warnings:")
            lines += [f"    - {v.format()}" for v in warnings]
        if self.toolchain.get("mathlib_rev"):
            lines.append(
                f"  checked by: {self.toolchain.get('lean_toolchain', '?')} "
                f"mathlib@{str(self.toolchain['mathlib_rev'])[:12]}"
            )
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "calculemus_version": self.calculemus_version,
            "created_at": self.created_at,
            "verdict": self.verdict.value,
            "problem_id": self.problem_id,
            "statement": self.statement,
            "statement_sha256": self.statement_sha256,
            "fingerprint": self.fingerprint,
            "informal": self.informal,
            "proof": self.proof,
            "source": self.source,
            "source_sha256": self.source_sha256,
            "compiled": self.compiled,
            "timed_out": self.timed_out,
            "axioms": list(self.axioms),
            "axiom_report_found": self.axiom_report_found,
            "violations": [
                {
                    "rule_id": v.rule_id,
                    "severity": v.severity.value,
                    "message": v.message,
                    "line": v.line,
                    "excerpt": v.excerpt,
                }
                for v in self.violations
            ],
            "reasons": list(self.reasons),
            "toolchain": dict(self.toolchain),
            "duration_s": round(self.duration_s, 3),
            "attempts": self.attempts,
            "provider": self.provider,
            "model": self.model,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Certificate:
        violations = tuple(
            Violation(
                rule_id=v.get("rule_id", ""),
                severity=RuleSeverity(v.get("severity", "warn")),
                message=v.get("message", ""),
                line=v.get("line", 0),
                excerpt=v.get("excerpt", ""),
            )
            for v in data.get("violations", [])
        )
        return cls(
            verdict=Verdict(data["verdict"]),
            problem_id=data.get("problem_id", ""),
            statement=data.get("statement", ""),
            statement_sha256=data.get("statement_sha256", ""),
            fingerprint=data.get("fingerprint", ""),
            informal=data.get("informal", ""),
            proof=data.get("proof", ""),
            source=data.get("source", ""),
            source_sha256=data.get("source_sha256", ""),
            compiled=data.get("compiled", False),
            timed_out=data.get("timed_out", False),
            axioms=tuple(data.get("axioms", ())),
            axiom_report_found=data.get("axiom_report_found", False),
            violations=violations,
            reasons=tuple(data.get("reasons", ())),
            toolchain=data.get("toolchain", {}),
            duration_s=data.get("duration_s", 0.0),
            attempts=data.get("attempts", 0),
            provider=data.get("provider", ""),
            model=data.get("model", ""),
            created_at=data.get("created_at", ""),
            schema_version=data.get("schema_version", CERTIFICATE_SCHEMA_VERSION),
            calculemus_version=data.get("calculemus_version", ""),
        )


class Auditor:
    """Applies the certification rule to a compile result."""

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()

    def audit(
        self,
        result: CompileResult,
        *,
        problem: Problem | None = None,
        proof: str = "",
        attempts: int = 1,
        provider: str = "",
        model: str = "",
    ) -> Certificate:
        source = result.source
        violations = tuple(
            check_source(source, allow_native_decide=self.config.allow_native_decide)
        )

        report = self._axiom_report(result, problem)
        reasons: list[str] = []

        if result.timed_out:
            reasons.append(f"the compiler timed out after {self.config.lean_timeout_s:g}s")
        elif not result.ok:
            count = len(result.errors)
            first = result.errors[0].message.splitlines()[0] if result.errors else ""
            reasons.append(
                f"the compiler reported {count} error(s)" + (f": {first}" if first else "")
            )

        reasons.extend(v.format() for v in violations if v.is_fatal)

        # Statement lock. Guaranteed by construction when `assemble` built the
        # file, but re-checked here because `calculemus verify` audits files
        # this process did not write.
        if problem is not None and problem.statement not in source:
            reasons.append(
                "the file does not contain the fixed statement verbatim — "
                "the theorem being proved is not the one that was asked"
            )

        if result.ok and not result.timed_out:
            if not report.found:
                reasons.append(
                    "the kernel's axiom report is missing, so the proof's "
                    "dependencies could not be confirmed"
                )
            else:
                if report.uses_sorry:
                    reasons.append(
                        "the kernel reports `sorryAx`: the proof is incomplete "
                        "somewhere in its dependency tree"
                    )
                unexpected = report.unexpected(self.config.allowed_axioms)
                non_sorry = [a for a in unexpected if a != "sorryAx"]
                if non_sorry:
                    reasons.append(
                        "the proof depends on non-standard axioms: "
                        + ", ".join(non_sorry)
                    )

        if result.timed_out or not result.ok:
            verdict = Verdict.FAILED
        elif reasons:
            verdict = Verdict.REJECTED
        else:
            verdict = Verdict.CERTIFIED

        return Certificate(
            verdict=verdict,
            problem_id=problem.id if problem else "",
            statement=problem.statement if problem else "",
            statement_sha256=problem.statement_sha256 if problem else "",
            fingerprint=problem.fingerprint if problem else "",
            informal=problem.informal if problem else "",
            proof=proof,
            source=source,
            source_sha256=_sha256(source),
            compiled=result.ok,
            timed_out=result.timed_out,
            axioms=report.axioms,
            axiom_report_found=report.found,
            violations=violations,
            reasons=tuple(reasons),
            toolchain=result.toolchain.to_dict(),
            duration_s=result.duration_s,
            attempts=attempts,
            provider=provider,
            model=model,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )

    @staticmethod
    def _axiom_report(result: CompileResult, problem: Problem | None) -> AxiomReport:
        text = "\n".join(
            [result.stdout, result.stderr, *(d.message for d in result.infos)]
        )
        return parse_axiom_report(text, declaration=problem.name if problem else "")
