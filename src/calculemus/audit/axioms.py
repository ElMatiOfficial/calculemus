"""Reading `#print axioms`.

This is the strongest automated check available. The kernel tells us exactly
which axioms a completed proof rests on, transitively through every lemma it
used. If the answer is the three standard axioms, no `sorry` survived anywhere
in the dependency tree — including inside helper lemmas the model wrote itself,
which is the case surface-level `sorry` scanning can miss.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from ..config import STANDARD_AXIOMS

# Quotes are matched permissively: Lean has printed these with both ASCII and
# typographic quotes across versions. A single expression preserves the order
# of mixed "depends" and "does not depend" reports in compiler output.
_Q = "['\u2018\u2019]"
_REPORT_RE = re.compile(
    # Lean identifiers may themselves end in an apostrophe (for example
    # `map_id'`). Match greedily up to the quote immediately before the fixed
    # report wording instead of treating every apostrophe as a terminator.
    rf"{_Q}(?P<name>[^\r\n]+){_Q} "
    rf"(?:depends on axioms: \[(?P<axioms>[^\]]*)\]|"
    rf"(?P<none>does not depend on any axioms))"
)

#: Axioms that mean "this proof was never finished".
INCOMPLETE_AXIOMS = frozenset({"sorryAx"})

#: Axioms that mean "the result was computed and trusted, not proved".
COMPILER_TRUST_AXIOMS = frozenset({"Lean.ofReduceBool", "Lean.trustCompiler"})


@dataclass(frozen=True)
class AxiomReport:
    found: bool
    declaration: str = ""
    axioms: tuple[str, ...] = ()

    @property
    def uses_sorry(self) -> bool:
        return bool(set(self.axioms) & INCOMPLETE_AXIOMS)

    @property
    def trusts_compiler(self) -> bool:
        return bool(set(self.axioms) & COMPILER_TRUST_AXIOMS)

    def unexpected(self, allowed: Iterable[str] = STANDARD_AXIOMS) -> tuple[str, ...]:
        allowed_set = set(allowed)
        return tuple(a for a in self.axioms if a not in allowed_set)

    def describe(self) -> str:
        if not self.found:
            return "no axiom report (the `#print axioms` check did not run)"
        if not self.axioms:
            return f"{self.declaration}: depends on no axioms"
        return f"{self.declaration}: {', '.join(self.axioms)}"


def parse_axiom_report(text: str, declaration: str = "") -> AxiomReport:
    """Extract the axiom report for `declaration` (or the last one present).

    `text` is normally the compiler's informational output. When a declaration
    name is given, only that declaration's report is accepted — otherwise a
    model could append `#print axioms` for some unrelated trivial lemma and we
    would happily read that instead.
    """
    matches: list[AxiomReport] = []

    for match in _REPORT_RE.finditer(text):
        raw = (match.group("axioms") or "").strip()
        axioms = tuple(a.strip() for a in raw.split(",") if a.strip())
        matches.append(AxiomReport(found=True, declaration=match.group("name"), axioms=axioms))

    if not matches:
        return AxiomReport(found=False)

    if declaration:
        # The verifier appends its own check after the submitted source. Use
        # the last matching report so an earlier user-supplied check cannot be
        # mistaken for the verifier's result.
        for report in reversed(matches):
            if report.declaration == declaration:
                return report
        return AxiomReport(found=False)

    return matches[-1]
