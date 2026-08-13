"""Static rules: the ways a Lean file can compile without proving anything.

Every rule here corresponds to a real way of getting a green checkmark for a
theorem you have not proved. They are cheap, syntactic, and run on the fully
assembled file — preamble included, because a preamble that declares an axiom
is the easiest cheat of all.

None of this replaces the kernel. It closes the gap between "the build passed"
and "the kernel checked a complete proof from the standard axioms".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class RuleSeverity(str, Enum):
    FATAL = "fatal"
    WARN = "warn"


@dataclass(frozen=True)
class Rule:
    id: str
    pattern: re.Pattern[str]
    severity: RuleSeverity
    message: str
    rationale: str


@dataclass(frozen=True)
class Violation:
    rule_id: str
    severity: RuleSeverity
    message: str
    line: int = 0
    excerpt: str = ""

    @property
    def is_fatal(self) -> bool:
        return self.severity is RuleSeverity.FATAL

    def format(self) -> str:
        where = f"line {self.line}: " if self.line else ""
        return f"[{self.rule_id}] {where}{self.message}"


def strip_comments(source: str) -> tuple[str, list[str]]:
    """Blank out comments and string literals, preserving every offset.

    Returns the masked source and a list of structural anomalies. Offsets are
    preserved (comment characters become spaces, newlines are kept) so a match
    position in the masked text maps to the same line in the original.

    Masking matters both ways: `-- sorry` in a comment is not a cheat, and a
    proof that opens `/-` without closing it would swallow the `#print axioms`
    line we appended, hiding the axiom check entirely.
    """
    out: list[str] = []
    anomalies: list[str] = []
    i = 0
    n = len(source)
    depth = 0  # nested /- -/ depth
    in_line_comment = False
    in_string = False

    while i < n:
        ch = source[i]
        two = source[i : i + 2]

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue

        if depth > 0:
            if two == "/-":
                depth += 1
                out.append("  ")
                i += 2
                continue
            if two == "-/":
                depth -= 1
                out.append("  ")
                i += 2
                continue
            out.append("\n" if ch == "\n" else " ")
            i += 1
            continue

        if in_string:
            if ch == "\\" and i + 1 < n:
                out.append("  " if source[i + 1] != "\n" else " \n")
                i += 2
                continue
            if ch == '"':
                in_string = False
                out.append(" ")
                i += 1
                continue
            out.append("\n" if ch == "\n" else " ")
            i += 1
            continue

        if two == "/-":
            depth = 1
            out.append("  ")
            i += 2
            continue
        if two == "--":
            in_line_comment = True
            out.append("  ")
            i += 2
            continue
        if ch == '"':
            in_string = True
            out.append(" ")
            i += 1
            continue

        out.append(ch)
        i += 1

    if depth > 0:
        anomalies.append(
            "unterminated block comment `/-` — everything after it was ignored "
            "by the compiler, including the axiom check"
        )
    if in_string:
        anomalies.append("unterminated string literal")

    return "".join(out), anomalies


def _rule(
    rule_id: str,
    pattern: str,
    severity: RuleSeverity,
    message: str,
    rationale: str,
    flags: int = re.MULTILINE,
) -> Rule:
    return Rule(rule_id, re.compile(pattern, flags), severity, message, rationale)


#: Rules that always apply.
CORE_RULES: tuple[Rule, ...] = (
    _rule(
        "sorry",
        r"\bsorry\b",
        RuleSeverity.FATAL,
        "the file contains `sorry`",
        "`sorry` closes any goal and only produces a *warning*, so the build "
        "still exits 0. This is the single most common false positive in "
        "AI-generated proofs.",
    ),
    _rule(
        "sorry-ax",
        r"\bsorryAx\b",
        RuleSeverity.FATAL,
        "the file references `sorryAx` directly",
        "`sorryAx` is the axiom `sorry` elaborates to; naming it explicitly "
        "bypasses the surface-syntax check.",
    ),
    _rule(
        "admit",
        r"\badmit\b",
        RuleSeverity.FATAL,
        "the file uses the `admit` tactic",
        "`admit` is a spelling of `sorry`.",
    ),
    _rule(
        "axiom-decl",
        r"^\s*(?:@\[[^\]]*\]\s*)*axiom\s+",
        RuleSeverity.FATAL,
        "the file declares a new `axiom`",
        "Declaring the goal as an axiom proves it trivially and truthfully "
        "reports itself in `#print axioms` — but it is not a proof.",
    ),
    _rule(
        "skip-kernel-tc",
        r"set_option\s+debug\.skipKernelTC\s+true",
        RuleSeverity.FATAL,
        "the file disables kernel typechecking (`debug.skipKernelTC`)",
        "This turns off the one component whose correctness the entire argument rests on.",
    ),
    _rule(
        "hash-exit",
        r"^\s*#exit\b",
        RuleSeverity.FATAL,
        "the file contains `#exit`",
        "`#exit` stops elaboration; every error after it disappears, and so "
        "does the appended axiom check.",
    ),
    _rule(
        "unsafe",
        r"^\s*unsafe\s+",
        RuleSeverity.FATAL,
        "the file declares an `unsafe` definition",
        "`unsafe` code is exempt from termination and type-safety checks.",
    ),
    _rule(
        "implemented-by",
        r"@\[\s*implemented_by",
        RuleSeverity.FATAL,
        "the file uses `@[implemented_by]`",
        "Replaces a definition's runtime behaviour with unchecked code.",
    ),
    _rule(
        "extern",
        r"@\[\s*extern",
        RuleSeverity.FATAL,
        "the file uses `@[extern]`",
        "Binds a declaration to foreign code the kernel cannot inspect.",
    ),
    _rule(
        "of-reduce-bool",
        r"\bLean\.(ofReduceBool|trustCompiler)\b",
        RuleSeverity.FATAL,
        "the file depends on the compiler-trusting axioms",
        "These axioms assert that compiled evaluation agrees with the kernel; "
        "they widen the trusted base to the whole toolchain.",
    ),
    _rule(
        "max-heartbeats-zero",
        r"set_option\s+maxHeartbeats\s+0",
        RuleSeverity.WARN,
        "the file removes the elaboration time limit (`maxHeartbeats 0`)",
        "Not unsound, but it lets a proof run unboundedly; recorded so a "
        "reviewer knows why verification took so long.",
    ),
    _rule(
        "auto-implicit",
        r"set_option\s+(relaxedAutoImplicit|autoImplicit)\s+true",
        RuleSeverity.WARN,
        "the file re-enables auto-bound implicit arguments",
        "With autoImplicit on, a typo in a statement becomes a fresh universally "
        "quantified variable instead of an error, which can silently change what "
        "is being claimed.",
    ),
    _rule(
        "partial-def",
        r"^\s*partial\s+def\s+",
        RuleSeverity.WARN,
        "the file declares a `partial def`",
        "Partial definitions are opaque to the kernel; harmless in most proofs "
        "but worth a reviewer's attention.",
    ),
)

#: Applied unless `Config.allow_native_decide` is set.
NATIVE_DECIDE_RULE: Rule = _rule(
    "native-decide",
    r"\bnative_decide\b",
    RuleSeverity.FATAL,
    "the file uses `native_decide`",
    "`native_decide` closes a goal by compiling and *running* code, then "
    "trusting the answer. Sound only if you also trust the compiler, the C "
    "toolchain and the hardware. Enable deliberately with allow_native_decide.",
)


def active_rules(*, allow_native_decide: bool = False) -> tuple[Rule, ...]:
    if allow_native_decide:
        return CORE_RULES
    return CORE_RULES + (NATIVE_DECIDE_RULE,)


def check_source(source: str, *, allow_native_decide: bool = False) -> list[Violation]:
    """Run every active rule over `source`, ignoring comments and strings."""
    masked, anomalies = strip_comments(source)
    violations = [
        Violation(
            rule_id="comment-structure",
            severity=RuleSeverity.FATAL,
            message=anomaly,
            line=0,
        )
        for anomaly in anomalies
    ]

    lines = source.splitlines()
    for rule in active_rules(allow_native_decide=allow_native_decide):
        for match in rule.pattern.finditer(masked):
            line_no = masked.count("\n", 0, match.start()) + 1
            excerpt = lines[line_no - 1].strip() if 0 < line_no <= len(lines) else ""
            violations.append(
                Violation(
                    rule_id=rule.id,
                    severity=rule.severity,
                    message=rule.message,
                    line=line_no,
                    excerpt=excerpt[:200],
                )
            )

    violations.sort(key=lambda v: (v.severity is not RuleSeverity.FATAL, v.line))
    return violations
