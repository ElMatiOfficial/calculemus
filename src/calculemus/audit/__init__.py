"""The trust boundary: deciding whether a successful build is a proof."""

from .axioms import AxiomReport, parse_axiom_report
from .certificate import Auditor, Certificate, Verdict
from .rules import CORE_RULES, Rule, RuleSeverity, Violation, check_source, strip_comments

__all__ = [
    "Auditor",
    "AxiomReport",
    "CORE_RULES",
    "Certificate",
    "Rule",
    "RuleSeverity",
    "Verdict",
    "Violation",
    "check_source",
    "parse_axiom_report",
    "strip_comments",
]
