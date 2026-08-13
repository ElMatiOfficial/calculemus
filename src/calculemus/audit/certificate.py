"""Turning a compile result into a certificate — or a refusal.

The verdict rule, in one sentence: a proof is certified only if the compiler
accepted it, no static rule fired, the kernel's own axiom report exists and
lists nothing outside the standard three, and the statement in the file is
byte-identical to the one a human fixed in advance.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from .._version import CERTIFICATE_SCHEMA_VERSION, __version__
from ..config import Config
from ..lean.runner import CompileResult
from ..problem import Problem
from .axioms import COMPILER_TRUST_AXIOMS, AxiomReport, parse_axiom_report
from .rules import RuleSeverity, Violation, check_source, strip_comments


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
    allowed_axioms: tuple[str, ...] = ()
    allow_native_decide: bool = False
    violations: tuple[Violation, ...] = ()
    reasons: tuple[str, ...] = ()
    toolchain: dict[str, Any] = field(default_factory=dict)
    duration_s: float = 0.0
    attempts: int = 0
    candidates: int = 1
    provider: str = ""
    model: str = ""
    created_at: str = ""
    schema_version: int = CERTIFICATE_SCHEMA_VERSION
    calculemus_version: str = __version__

    @property
    def certified(self) -> bool:
        return self.verdict is Verdict.CERTIFIED

    def summary(self, *, subject: str = "") -> str:
        head = f"{self.verdict.marker:<6} {subject or self.problem_id or '<file>'}"
        if self.certified:
            axioms = ", ".join(self.axioms) if self.axioms else "none"
            return f"{head}  [axioms: {axioms}]"
        if self.reasons:
            return f"{head}  {self.reasons[0]}"
        return head

    def report(self, *, subject: str = "") -> str:
        """Full human-readable explanation of the verdict."""
        lines = [self.summary(subject=subject)]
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
            "allowed_axioms": list(self.allowed_axioms),
            "allow_native_decide": self.allow_native_decide,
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
            "candidates": self.candidates,
            "provider": self.provider,
            "model": self.model,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Certificate:
        if not isinstance(data, dict):
            raise TypeError("certificate record must be a JSON object")

        schema_version = data.get("schema_version", 1)
        if isinstance(schema_version, bool) or not isinstance(schema_version, int):
            raise TypeError("certificate field 'schema_version' must be an integer")
        if schema_version >= 2:
            missing_policy = {"allowed_axioms", "allow_native_decide"} - data.keys()
            if missing_policy:
                raise TypeError(
                    "certificate schema v2 is missing policy field(s): "
                    + ", ".join(sorted(missing_policy))
                )

        def string_list(name: str) -> tuple[str, ...]:
            value = data.get(name, [])
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise TypeError(f"certificate field {name!r} must be an array of strings")
            return tuple(value)

        raw_violations = data.get("violations", [])
        if not isinstance(raw_violations, list):
            raise TypeError("certificate field 'violations' must be an array")
        if any(not isinstance(item, dict) for item in raw_violations):
            raise TypeError("every certificate violation must be a JSON object")

        toolchain = data.get("toolchain", {})
        if not isinstance(toolchain, dict):
            raise TypeError("certificate field 'toolchain' must be a JSON object")
        allow_native_decide = data.get("allow_native_decide", False)
        if not isinstance(allow_native_decide, bool):
            raise TypeError("certificate field 'allow_native_decide' must be a boolean")

        violations = tuple(
            Violation(
                rule_id=v.get("rule_id", ""),
                severity=RuleSeverity(v.get("severity", "warn")),
                message=v.get("message", ""),
                line=v.get("line", 0),
                excerpt=v.get("excerpt", ""),
            )
            for v in raw_violations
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
            axioms=string_list("axioms"),
            axiom_report_found=data.get("axiom_report_found", False),
            allowed_axioms=string_list("allowed_axioms"),
            allow_native_decide=allow_native_decide,
            violations=violations,
            reasons=string_list("reasons"),
            toolchain=dict(toolchain),
            duration_s=data.get("duration_s", 0.0),
            attempts=data.get("attempts", 0),
            candidates=data.get("candidates", 1),
            provider=data.get("provider", ""),
            model=data.get("model", ""),
            created_at=data.get("created_at", ""),
            # Records written before the schema field existed are legacy v1,
            # not silently upgraded to the current trust policy.
            schema_version=schema_version,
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
        declaration: str = "",
        check_axioms: bool = True,
    ) -> Certificate:
        source = result.source
        violations = tuple(
            check_source(source, allow_native_decide=self.config.allow_native_decide)
        )

        report = (
            self._axiom_report(result, problem, declaration)
            if check_axioms
            else AxiomReport(found=False)
        )
        reasons: list[str] = []

        if result.timed_out:
            reasons.append(f"the compiler timed out after {self.config.lean_timeout_s:g}s")
        elif not result.ok:
            if result.errors:
                first = result.errors[0].format().splitlines()[0]
                reasons.append(f"the compiler reported {len(result.errors)} error(s): {first}")
            else:
                reasons.append(
                    f"the compiler exited {result.exit_code}: " + result.feedback(max_items=1)
                )

        reasons.extend(v.format() for v in violations if v.is_fatal)

        # Statement lock. Guaranteed by construction when `assemble` built the
        # file, but re-checked here because `calculemus verify` audits files
        # this process did not write.
        if problem is not None and source != problem.assemble(proof):
            reasons.append(
                "the compiled source is not exactly the file assembled from the fixed "
                "statement and submitted proof — the theorem may have drifted"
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
                allowed_axioms = set(self.config.allowed_axioms)
                if self.config.allow_native_decide:
                    allowed_axioms.update(COMPILER_TRUST_AXIOMS)
                unexpected = report.unexpected(allowed_axioms)
                if self.config.allow_native_decide:
                    unexpected = tuple(
                        axiom for axiom in unexpected if not _is_native_decide_axiom(axiom)
                    )
                non_sorry = [a for a in unexpected if a != "sorryAx"]
                if non_sorry:
                    reasons.append(
                        "the proof depends on non-standard axioms: " + ", ".join(non_sorry)
                    )

        if result.timed_out or not result.ok:
            verdict = Verdict.FAILED
        elif reasons:
            verdict = Verdict.REJECTED
        else:
            verdict = Verdict.CERTIFIED

        toolchain = result.toolchain.to_dict()
        toolchain["verifier_args"] = list(result.verifier_options)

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
            allowed_axioms=tuple(sorted(self.config.allowed_axioms)),
            allow_native_decide=self.config.allow_native_decide,
            violations=violations,
            reasons=tuple(reasons),
            toolchain=toolchain,
            duration_s=result.duration_s,
            attempts=attempts,
            provider=provider,
            model=model,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )

    @staticmethod
    def _axiom_report(
        result: CompileResult,
        problem: Problem | None,
        declaration: str = "",
    ) -> AxiomReport:
        expected = problem.qualified_name if problem else declaration
        if not expected:
            return AxiomReport(found=False)

        masked, _anomalies = strip_comments(result.source)
        check_pattern = re.compile(
            rf"^[ \t]*#print[ \t]+axioms[ \t]+(?:_root_\.)?"
            rf"{re.escape(expected)}[ \t]*$"
        )
        check_lines = [
            line_no
            for line_no, line in enumerate(masked.splitlines(), start=1)
            if check_pattern.match(line)
        ]
        if not check_lines:
            return AxiomReport(found=False)

        check_line = check_lines[-1]
        text = "\n".join(
            diagnostic.message for diagnostic in result.infos if diagnostic.line == check_line
        )
        return parse_axiom_report(text, declaration=expected)


def _is_native_decide_axiom(name: str) -> bool:
    """Recognize the per-invocation axiom emitted by modern `native_decide`."""
    return "._native.native_decide.ax_" in name
