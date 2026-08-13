"""Prompts, and the parsing of what comes back.

The model is asked for one thing only: the text that goes after ``:=``. It is
not asked for the statement, the imports, or the file. That keeps the statement
lock (see `problem.py`) intact by construction — but models will still echo the
whole declaration back sometimes, so `extract_proof` cuts it away rather than
letting the assembled file end up with two `theorem` headers.
"""

from __future__ import annotations

import re

from ..audit.certificate import Certificate
from ..lean.runner import CompileResult
from ..problem import Problem

SYSTEM_PROMPT = """\
You are a Lean 4 proof engineer working against Mathlib. You will be given a \
theorem statement that has already been fixed. Your job is to produce the proof \
term or tactic block that goes after `:=`.

Rules:
- Reply with a single ```lean code block containing ONLY what follows `:=`.
  Usually that means a tactic block starting with `by`.
- Do not restate the theorem. Do not write `import` or `open` lines.
- Never use `sorry`, `admit`, `native_decide`, or `axiom`. A proof containing \
any of them is rejected outright, so an honest failure is more useful than a \
fake success.
- Prefer existing Mathlib lemmas over reproving things from scratch.
- If you need helper lemmas, `have` statements inside the tactic block are fine.

The proof is checked by the Lean compiler and then audited for `sorry` and for \
non-standard axioms. Only `propext`, `Classical.choice` and `Quot.sound` are \
permitted. There is no partial credit and no way to talk your way past the \
kernel.
"""

_FENCE_RE = re.compile(r"```(?:lean4?|Lean4?)?[ \t]*\n(?P<body>.*?)```", re.DOTALL)
_DECL_RE = re.compile(r"^[ \t]*(?:theorem|lemma)\b", re.MULTILINE)
_IMPORT_RE = re.compile(r"^[ \t]*import\b.*$", re.MULTILINE)


def extract_proof(text: str) -> str:
    """Pull the proof body out of a model response.

    Handles the three things models actually do: wrap the answer in a fenced
    block, echo the full declaration, and prepend imports.
    """
    match = _FENCE_RE.search(text)
    body = match.group("body") if match else text
    body = body.strip("\n")

    declaration = _DECL_RE.search(body)
    if declaration:
        assign = body.find(":=", declaration.start())
        if assign != -1:
            # lstrip the horizontal gap after `:=` — otherwise the body starts
            # with a stray space and `assemble` indents it one column too far.
            body = body[assign + 2 :].lstrip(" \t")

    body = _IMPORT_RE.sub("", body)
    return body.strip("\n").rstrip()


def initial_prompt(problem: Problem, *, candidate: int = 1) -> str:
    parts = [f"Prove the following Lean 4 theorem.\n\n```lean\n{problem.statement}\n```"]
    if problem.informal:
        parts.append(f"Informally, this says: {problem.informal}")
    if problem.preamble.strip() and problem.preamble.strip() != "import Mathlib":
        parts.append(f"The file's preamble is:\n\n```lean\n{problem.preamble.strip()}\n```")
    if candidate > 1:
        parts.append(
            f"This is independent candidate {candidate}. Try a materially different proof "
            "strategy from the most obvious first approach."
        )
    parts.append("Reply with only the proof body — the text that follows `:=`.")
    return "\n\n".join(parts)


def repair_prompt(certificate: Certificate, result: CompileResult) -> str:
    """Tell the model exactly why the last attempt was not accepted."""
    parts: list[str] = []

    if result.timed_out:
        parts.append(
            "That attempt timed out. The proof is looping or the search is too "
            "expensive — write something shorter and more explicit."
        )
    elif not result.ok:
        parts.append("That attempt did not compile. The compiler said:\n\n" + result.feedback())
    else:
        parts.append(
            "That attempt compiled, but it was rejected by the audit:\n\n"
            + "\n".join(f"- {reason}" for reason in certificate.reasons)
        )

    parts.append(
        "Here is the exact file that was compiled, with line numbers:\n\n"
        f"```lean\n{result.annotated_source()}\n```"
    )
    parts.append("Try again. Reply with only the corrected proof body.")
    return "\n\n".join(parts)
