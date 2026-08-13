"""Problem definitions, and the rule that the model never writes the statement.

The single most important property of this pipeline: a certificate says "this
*specific* theorem was proved". That is only meaningful if the theorem is fixed
by a human before the model runs.

Most AI-proof systems ask a model for a whole file and then diff the statement
it returned against the statement they wanted. That is a check you can fail to
run, and a diff you can get subtly wrong (whitespace, implicit binders,
universe annotations). Here the model is never given the opportunity: it
returns only the text that follows ``:=``, and `Problem.assemble` builds the
file around it. Statement drift is not detected, it is impossible.
"""

from __future__ import annotations

import hashlib
import json
import re
import textwrap
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .errors import ProblemError

_DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)*"
    r"(?:(?:private|protected|nonrec|noncomputable)\s+)*"
    r"(?P<kind>theorem|lemma)\s+"
    r"(?P<name>[^\s:(){}\[\]⦃⦄⟨⟩]+)",
    re.MULTILINE,
)

DEFAULT_PREAMBLE = "import Mathlib\n"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Problem:
    """A formal goal, fixed by a human, that a model may attempt to prove.

    Attributes:
        id: Stable identifier, used as the ledger key.
        statement: The declaration up to but *not including* ``:=``.
            e.g. ``theorem add_zero_eq (n : Nat) : n + 0 = n``
        informal: The natural-language statement this is supposed to mean.
            Never fed to the compiler; it exists so a human can check that the
            formalisation says what it claims to say. This is the part no
            machine can certify, and pretending otherwise is the main way
            formal-proof pipelines mislead people.
        preamble: Imports/opens/definitions placed above the statement. Part of
            the fingerprint, because a preamble can change what the statement
            means.
    """

    id: str
    statement: str
    informal: str = ""
    preamble: str = DEFAULT_PREAMBLE
    tags: tuple[str, ...] = ()
    source: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        statement = self.statement.strip()
        if not statement:
            raise ProblemError(f"problem {self.id!r}: empty statement")

        if ":=" in statement:
            raise ProblemError(
                f"problem {self.id!r}: the statement contains ':='.\n"
                "A statement must be proof-free — everything after ':=' is the "
                "model's job. If you need a local definition, put it in the "
                "preamble as a top-level `def` instead of a `let ... :=`."
            )
        if re.search(r"\bsorry\b", statement):
            raise ProblemError(f"problem {self.id!r}: the statement contains `sorry`")

        match = _DECL_RE.match(statement)
        if match is None:
            raise ProblemError(
                f"problem {self.id!r}: statement must begin with `theorem` or "
                "`lemma` followed by a name. Anonymous `example`s cannot be "
                "audited, because `#print axioms` needs something to point at."
            )

        object.__setattr__(self, "statement", statement)
        object.__setattr__(self, "tags", tuple(self.tags))

    @property
    def name(self) -> str:
        """The declaration name, used for `#print axioms`.

        Recomputed rather than stored: a cached `_name` field would be picked
        up by `dataclasses.asdict`, land in the serialised problem, and then be
        rejected as an unknown field on the way back in.
        """
        match = _DECL_RE.match(self.statement)
        assert match is not None, "validated in __post_init__"
        return match.group("name")

    @property
    def statement_sha256(self) -> str:
        return _sha256(self.statement)

    @property
    def fingerprint(self) -> str:
        """Hash of everything that determines *what is being claimed*.

        Covers the preamble as well as the statement: a preamble that redefines
        a symbol can turn a hard theorem into a trivial one, so a certificate
        that pinned only the statement would be forgeable.
        """
        return _sha256(self.preamble + "\x00" + self.statement)

    def assemble(self, proof: str, *, axiom_check: bool = True) -> str:
        """Build the complete Lean file for a candidate `proof`.

        `proof` is everything after ``:=`` — either a tactic block starting
        with ``by`` or a raw term. It is re-indented to sit under the
        declaration, which makes the assembled file insensitive to whatever
        indentation the model happened to emit.
        """
        body = textwrap.dedent(proof.strip("\n").rstrip())
        if not body.strip():
            body = "by sorry"  # keeps the file syntactically valid; the audit
            # will reject it, which is exactly the behaviour we want for an
            # empty model response.
        indented = textwrap.indent(body, "  ")

        parts = [self.preamble.rstrip("\n"), "", self.statement + " :=", indented]
        if axiom_check:
            parts += ["", f"#print axioms {self.name}"]
        return "\n".join(parts) + "\n"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["tags"] = list(self.tags)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Problem:
        known = {f for f in ("id", "statement", "informal", "preamble", "tags", "source", "metadata")}
        unknown = set(data) - known
        if unknown:
            raise ProblemError(f"unknown problem fields: {sorted(unknown)}")
        payload = dict(data)
        payload["tags"] = tuple(payload.get("tags", ()) or ())
        return cls(**payload)  # type: ignore[arg-type]


def load_problems(path: str | Path) -> list[Problem]:
    """Load problems from a JSON list, a single JSON object, or JSON Lines."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    stripped = text.lstrip()

    if stripped.startswith("["):
        raw = json.loads(text)
    elif stripped.startswith("{") and "\n{" not in stripped.rstrip():
        raw = [json.loads(text)]
    else:
        raw = [json.loads(line) for line in text.splitlines() if line.strip()]

    problems = [Problem.from_dict(item) for item in raw]
    seen: set[str] = set()
    for problem in problems:
        if problem.id in seen:
            raise ProblemError(f"duplicate problem id {problem.id!r} in {path}")
        seen.add(problem.id)
    return problems


def load_problem_dir(path: str | Path) -> list[Problem]:
    """Load every `*.json`/`*.jsonl` problem file under a directory."""
    path = Path(path)
    problems: list[Problem] = []
    for file in sorted(path.rglob("*.json")) + sorted(path.rglob("*.jsonl")):
        problems.extend(load_problems(file))
    return problems
