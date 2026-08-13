"""The encyclopedia: an append-only record of what has been certified.

JSON Lines, one certificate per line, never rewritten. Each record carries the
full source, its hash, and the toolchain that checked it, so a third party can
re-run the verification rather than taking the ledger's word for it — which is
the only sense in which a ledger like this is worth anything.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .._version import CERTIFICATE_SCHEMA_VERSION
from ..audit.axioms import COMPILER_TRUST_AXIOMS
from ..audit.certificate import Certificate, Verdict
from ..audit.rules import check_source
from ..errors import LedgerError
from ..lean.runner import VERIFIER_LEAN_ARGS


@dataclass(frozen=True)
class LedgerStats:
    total: int = 0
    certified: int = 0
    rejected: int = 0
    failed: int = 0
    distinct_problems: int = 0

    def format(self) -> str:
        return (
            f"{self.total} record(s): {self.certified} certified, "
            f"{self.rejected} rejected, {self.failed} failed "
            f"({self.distinct_problems} distinct problem(s))"
        )


class Ledger:
    """Append-only certificate store."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def append(self, certificate: Certificate) -> None:
        line = json.dumps(certificate.to_dict(), ensure_ascii=False, sort_keys=True)
        if "\n" in line:  # pragma: no cover - json.dumps never emits raw newlines
            raise LedgerError("refusing to write a record containing a newline")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError as exc:
            raise LedgerError(f"could not append to ledger {self.path}: {exc}") from exc

    def records(self) -> Iterator[Certificate]:
        if not self.path.is_file():
            return
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                for lineno, line in enumerate(handle, start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield Certificate.from_dict(json.loads(line))
                    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                        raise LedgerError(f"{self.path}:{lineno}: corrupt record: {exc}") from exc
        except LedgerError:
            raise
        except (OSError, UnicodeError) as exc:
            raise LedgerError(f"could not read ledger {self.path}: {exc}") from exc

    def find(self, problem_id: str) -> list[Certificate]:
        return [c for c in self.records() if c.problem_id == problem_id]

    def latest_certified(self) -> dict[str, Certificate]:
        """Most recent certified record per problem id."""
        out: dict[str, Certificate] = {}
        for certificate in self.records():
            if certificate.certified and certificate.problem_id:
                out[certificate.problem_id] = certificate
        return out

    def stats(self) -> LedgerStats:
        total = certified = rejected = failed = 0
        seen: set[str] = set()
        for certificate in self.records():
            total += 1
            seen.add(certificate.problem_id)
            if certificate.verdict is Verdict.CERTIFIED:
                certified += 1
            elif certificate.verdict is Verdict.REJECTED:
                rejected += 1
            else:
                failed += 1
        return LedgerStats(total, certified, rejected, failed, len(seen))

    def check_integrity(self) -> list[str]:
        """Recompute every record's hashes.

        Catches a ledger that has been edited by hand — which is exactly what
        someone would do to add a theorem that was never actually proved.
        """
        problems: list[str] = []
        for index, certificate in enumerate(self.records(), start=1):
            if certificate.source:
                digest = hashlib.sha256(certificate.source.encode("utf-8")).hexdigest()
                if digest != certificate.source_sha256:
                    problems.append(
                        f"record {index} ({certificate.problem_id}): source hash mismatch"
                    )
            if certificate.statement:
                digest = hashlib.sha256(certificate.statement.encode("utf-8")).hexdigest()
                if digest != certificate.statement_sha256:
                    problems.append(
                        f"record {index} ({certificate.problem_id}): statement hash mismatch"
                    )
                if certificate.source and certificate.statement not in certificate.source:
                    problems.append(
                        f"record {index} ({certificate.problem_id}): "
                        "recorded source does not contain the recorded statement"
                    )
            if certificate.certified and not certificate.axiom_report_found:
                problems.append(
                    f"record {index} ({certificate.problem_id}): certified without an axiom report"
                )
            if certificate.certified:
                prefix = f"record {index} ({certificate.problem_id})"
                if certificate.schema_version < CERTIFICATE_SCHEMA_VERSION:
                    problems.append(f"{prefix}: certified record does not state its axiom policy")
                if not certificate.compiled:
                    problems.append(f"{prefix}: certified without a successful compile")
                if certificate.timed_out:
                    problems.append(f"{prefix}: certified after a compiler timeout")
                if certificate.reasons:
                    problems.append(f"{prefix}: certified despite rejection reasons")
                if any(violation.is_fatal for violation in certificate.violations):
                    problems.append(f"{prefix}: certified despite fatal recorded violations")
                if "sorryAx" in certificate.axioms:
                    problems.append(f"{prefix}: certified with the incomplete axiom sorryAx")
                allowed_axioms = set(certificate.allowed_axioms)
                if certificate.allow_native_decide:
                    allowed_axioms.update(COMPILER_TRUST_AXIOMS)
                unexpected_axioms = [
                    axiom
                    for axiom in certificate.axioms
                    if axiom not in allowed_axioms
                    and not (
                        certificate.allow_native_decide and "._native.native_decide.ax_" in axiom
                    )
                ]
                if unexpected_axioms:
                    problems.append(
                        f"{prefix}: certified outside its recorded axiom policy: "
                        + ", ".join(unexpected_axioms)
                    )
                if certificate.toolchain.get("verifier_args") != list(VERIFIER_LEAN_ARGS):
                    problems.append(
                        f"{prefix}: certified without the required kernel-checking verifier options"
                    )
                fatal_source_violations = [
                    violation
                    for violation in check_source(
                        certificate.source,
                        allow_native_decide=certificate.allow_native_decide,
                    )
                    if violation.is_fatal
                ]
                if fatal_source_violations:
                    problems.append(
                        f"{prefix}: certified source has fatal audit violation(s): "
                        + ", ".join(v.rule_id for v in fatal_source_violations)
                    )
        return problems
