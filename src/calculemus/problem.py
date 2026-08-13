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
_SCOPE_EVENT_RE = re.compile(
    r"^[ \t]*(?:"
    r"(?P<namespace>namespace)\b[ \t]+(?P<namespace_name>[^ \t\r\n]+)|"
    r"(?P<section>section)\b(?:[ \t]+(?P<section_name>[^ \t\r\n]+))?|"
    r"(?P<mutual>mutual)\b|"
    r"(?P<end>end)\b(?:[ \t]+(?P<end_name>[^ \t\r\n]+))?|"
    r"(?:@\[[^\]]*\]\s*)*"
    r"(?:(?:private|protected|nonrec|noncomputable)\s+)*"
    r"(?P<kind>theorem|lemma)\s+"
    r"(?P<declaration>[^\s:(){}\[\]⦃⦄⟨⟩]+)"
    r")",
    re.MULTILINE,
)

DEFAULT_PREAMBLE = "import Mathlib\n"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def declaration_names(source: str) -> list[str]:
    """Return theorem/lemma names, qualified by their namespace scopes."""
    # Imported lazily to keep the problem model independent of the audit
    # package while it is being initialized.
    from .audit.rules import strip_comments

    masked, _anomalies = strip_comments(source)
    scopes: list[tuple[str, str]] = []
    names: list[str] = []

    for match in _SCOPE_EVENT_RE.finditer(masked):
        if match.group("namespace"):
            scopes.append(("namespace", match.group("namespace_name")))
        elif match.group("section"):
            scopes.append(("section", match.group("section_name") or ""))
        elif match.group("mutual"):
            # `mutual ... end` is not a namespace, but it consumes an `end`.
            # Tracking it prevents that `end` from accidentally closing the
            # surrounding namespace in our lightweight declaration scanner.
            scopes.append(("mutual", ""))
        elif match.group("end"):
            end_name = match.group("end_name") or ""
            if end_name:
                # Named `end Foo` should only close the matching named scope.
                # Valid Lean normally makes it the innermost one, while the
                # search keeps this scanner conservative on malformed input.
                for index in range(len(scopes) - 1, -1, -1):
                    if scopes[index][1] == end_name:
                        del scopes[index:]
                        break
            elif scopes:
                scopes.pop()
        else:
            name = match.group("declaration")
            if name.startswith("_root_."):
                names.append(name.removeprefix("_root_."))
                continue
            prefix = ".".join(
                scope_name for scope_kind, scope_name in scopes if scope_kind == "namespace"
            )
            names.append(f"{prefix}.{name}" if prefix else name)

    return names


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
        if not isinstance(self.id, str) or not self.id.strip():
            raise ProblemError("problem id must be a non-empty string")
        if not isinstance(self.statement, str):
            raise ProblemError(f"problem {self.id!r}: statement must be a string")
        for field_name in ("informal", "preamble", "source"):
            if not isinstance(getattr(self, field_name), str):
                raise ProblemError(f"problem {self.id!r}: {field_name} must be a string")
        if not isinstance(self.tags, (list, tuple)) or not all(
            isinstance(tag, str) and tag for tag in self.tags
        ):
            raise ProblemError(f"problem {self.id!r}: tags must be a list of non-empty strings")
        if not isinstance(self.metadata, dict):
            raise ProblemError(f"problem {self.id!r}: metadata must be a JSON object")

        object.__setattr__(self, "id", self.id.strip())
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
    def qualified_name(self) -> str:
        """Declaration name as Lean reports it, including namespace scopes."""
        names = declaration_names(self.preamble + "\n" + self.statement)
        assert names, "validated in __post_init__"
        return names[-1]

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
            parts += ["", f"#print axioms _root_.{self.qualified_name}"]
        return "\n".join(parts) + "\n"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["tags"] = list(self.tags)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Problem:
        if not isinstance(data, dict):
            raise ProblemError(f"each problem must be a JSON object, got {type(data).__name__}")
        known = {
            f for f in ("id", "statement", "informal", "preamble", "tags", "source", "metadata")
        }
        unknown = set(data) - known
        if unknown:
            raise ProblemError(f"unknown problem fields: {sorted(unknown)}")
        missing = {"id", "statement"} - set(data)
        if missing:
            raise ProblemError(f"missing required problem fields: {sorted(missing)}")
        payload = dict(data)
        raw_tags = payload.get("tags", ())
        if raw_tags is None:
            raw_tags = ()
        if not isinstance(raw_tags, (list, tuple)):
            raise ProblemError("problem tags must be a JSON list of strings")
        payload["tags"] = tuple(raw_tags)
        try:
            return cls(**payload)  # type: ignore[arg-type]
        except TypeError as exc:
            raise ProblemError(f"invalid problem fields: {exc}") from exc


def load_problems(path: str | Path) -> list[Problem]:
    """Load problems from a JSON list, a single JSON object, or JSON Lines."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ProblemError(f"could not read problem file {path}: {exc}") from exc
    stripped = text.strip()
    if not stripped:
        return []
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as exc:
        document_error = exc
        lines = [
            (lineno, line) for lineno, line in enumerate(text.splitlines(), start=1) if line.strip()
        ]
        looks_like_jsonl = len(lines) > 1 and all(
            line.lstrip().startswith("{") for _lineno, line in lines
        )
        if not looks_like_jsonl:
            raise ProblemError(f"{path}:{exc.lineno}:{exc.colno}: invalid JSON: {exc.msg}") from exc

        decoded = []
        for lineno, line in lines:
            try:
                decoded.append(json.loads(line))
            except json.JSONDecodeError as line_error:
                raise ProblemError(
                    f"{path}:{lineno}:{line_error.colno}: invalid JSON: {line_error.msg}"
                ) from line_error

        if not decoded:  # pragma: no cover - guarded by looks_like_jsonl
            raise ProblemError(
                f"{path}:{document_error.lineno}:{document_error.colno}: "
                f"invalid JSON: {document_error.msg}"
            ) from document_error

    if isinstance(decoded, dict):
        raw = [decoded]
    elif isinstance(decoded, list):
        raw = decoded
    else:
        raise ProblemError(f"{path}: expected a JSON object, list, or JSON Lines")

    try:
        problems = [Problem.from_dict(item) for item in raw]
    except ProblemError as exc:
        raise ProblemError(f"{path}: {exc}") from exc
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
    seen: dict[str, Path] = {}
    for file in sorted(path.rglob("*.json")) + sorted(path.rglob("*.jsonl")):
        for problem in load_problems(file):
            if problem.id in seen:
                raise ProblemError(
                    f"duplicate problem id {problem.id!r} in {seen[problem.id]} and {file}"
                )
            seen[problem.id] = file
            problems.append(problem)
    return problems
