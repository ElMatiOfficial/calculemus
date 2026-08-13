"""Command line interface.

Output is deliberately ASCII: this runs on Windows consoles using legacy code
pages, where a checkmark raises UnicodeEncodeError and takes the whole run
down with it.

Exit codes: 0 = everything asked for succeeded, 1 = a proof was not certified,
2 = the environment is not set up.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from ._version import __version__
from .audit.certificate import Auditor
from .config import Config
from .errors import CalculemusError
from .lean.runner import LeanRunner
from .lean.workspace import bootstrap_commands, workspace_status
from .ledger import Ledger
from .problem import Problem, declaration_names, load_problem_dir, load_problems
from .prover import Prover
from .providers.base import get_provider
from .providers.replay import ReplayProvider


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def _positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def _prepare_verification_source(
    source: str,
    *,
    axiom_check: bool = True,
    declaration: str = "",
) -> tuple[str, str]:
    """Select one declaration and append our own dependency check.

    Existing ``#print axioms`` commands are deliberately ignored. They may
    target a different theorem, and comments containing that text are not
    evidence that any check ran.
    """
    names = declaration_names(source)
    if not names:
        raise CalculemusError("the file contains no named theorem or lemma to verify")

    declaration = declaration.removeprefix("_root_.")
    if declaration:
        if declaration not in names:
            raise CalculemusError(
                f"no theorem or lemma named {declaration!r}; found: {', '.join(names)}"
            )
    elif len(names) > 1:
        raise CalculemusError(
            "the file contains multiple theorems/lemmas; select one with "
            f"--declaration (found: {', '.join(names)})"
        )
    else:
        declaration = names[0]
    if axiom_check:
        source = source.rstrip("\n") + f"\n\n#print axioms _root_.{declaration}\n"
    return source, declaration


def _config_from_args(args: argparse.Namespace) -> Config:
    config = Config.from_env()
    if getattr(args, "workspace", None):
        config = config.with_(workspace=Path(args.workspace).expanduser().resolve())
    if getattr(args, "ledger", None):
        config = config.with_(ledger_path=Path(args.ledger))
    if getattr(args, "timeout", None):
        config = config.with_(lean_timeout_s=float(args.timeout))
    if getattr(args, "attempts", None):
        config = config.with_(max_attempts=int(args.attempts))
    if getattr(args, "candidates", None):
        config = config.with_(candidates=int(args.candidates))
    if getattr(args, "allow_native_decide", False):
        config = config.with_(allow_native_decide=True)
    if getattr(args, "provider", None):
        config = config.with_(provider=args.provider)
    if getattr(args, "model", None):
        config = config.with_(model=args.model)
    return config


# --------------------------------------------------------------------------- #
# commands


def cmd_doctor(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    status = workspace_status(config)

    print(f"calculemus {__version__}")
    print(f"  workspace      : {status.path}")
    print(f"  lake           : {status.lake_executable or 'NOT FOUND'}")
    print(f"  lake project   : {'yes' if status.is_lake_project else 'no'}")
    print(f"  mathlib present: {'yes' if status.mathlib_present else 'no'}")
    print(f"  mathlib built  : {'yes' if status.mathlib_built else 'no'}")
    if status.toolchain.lean_toolchain:
        print(f"  toolchain      : {status.toolchain.lean_toolchain}")
    if status.toolchain.mathlib_rev:
        print(f"  mathlib rev    : {status.toolchain.mathlib_rev}")
    print(f"  provider       : {config.provider or '(none)'} {config.model}".rstrip())
    print(f"  ledger         : {config.ledger_path}")

    if status.ready:
        print("\nVERIFIER READY")
        return 0
    print("\nVERIFIER NOT READY:")
    for problem in status.problems():
        print(f"  - {problem}")
    print("\nRun `calculemus bootstrap` for the setup commands.")
    return 2


def cmd_bootstrap(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    print("Run these to build the verifier. They download several gigabytes.\n")
    for description, command in bootstrap_commands(config):
        print(f"# {description}")
        print(f"{command}\n")
    if sys.platform == "win32":
        print(
            "These commands are PowerShell-native; the included script performs "
            "the remaining setup after elan is installed."
        )
    print(f"\nThe workspace is deliberately outside your repo: {config.workspace}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Compile and audit a Lean file that already exists.

    Useful on its own: point it at a proof someone sent you and find out
    whether it is complete, without reading it.
    """
    config = _config_from_args(args)
    path = Path(args.file)
    if not path.is_file():
        print(f"no such file: {path}", file=sys.stderr)
        return 2

    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"could not read {path}: {exc}", file=sys.stderr)
        return 2

    try:
        source, declaration = _prepare_verification_source(
            source,
            axiom_check=not args.no_axiom_check,
            declaration=args.declaration or "",
        )
    except CalculemusError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    runner = LeanRunner(config)
    try:
        result = runner.compile(source, stem=path.stem)
    except CalculemusError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    certificate = Auditor(config).audit(
        result,
        declaration=declaration,
        check_axioms=not args.no_axiom_check,
    )
    if args.json:
        payload = certificate.to_dict()
        payload["file"] = str(path)
        payload["declaration"] = declaration
        print(json.dumps(payload, indent=2))
    else:
        print(certificate.report(subject=f"{path} :: {declaration}"))
    return 0 if certificate.certified else 1


def _load_problems(args: argparse.Namespace) -> list[Problem]:
    target = Path(args.problems)
    problems = load_problem_dir(target) if target.is_dir() else load_problems(target)
    if getattr(args, "id", None):
        wanted = set(args.id)
        problems = [p for p in problems if p.id in wanted]
        missing = wanted - {p.id for p in problems}
        if missing:
            raise CalculemusError(f"no such problem id(s): {', '.join(sorted(missing))}")
    return problems


def cmd_prove(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    try:
        problems = _load_problems(args)
    except CalculemusError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not problems:
        print("no problems selected", file=sys.stderr)
        return 2

    if args.replay:
        provider = ReplayProvider.from_file(args.replay)
    else:
        try:
            provider = get_provider(config.provider, config.model)
        except CalculemusError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    runner = LeanRunner(config)
    prover = Prover(config=config, runner=runner, provider=provider)
    ledger = Ledger(config.ledger_path)

    certified = 0
    for problem in problems:
        print(f"--- {problem.id}", flush=True)
        try:
            run = prover.prove(
                problem,
                on_attempt=None if args.quiet else _print_attempt,
            )
        except CalculemusError as exc:
            print(f"  {exc}", file=sys.stderr)
            return 2
        print(run.report())
        if not args.no_ledger:
            ledger.append(run.certificate)
        certified += int(run.certified)

    print(f"\n{certified}/{len(problems)} certified")
    return 0 if certified == len(problems) else 1


def _print_attempt(attempt) -> None:
    duration = attempt.certificate.duration_s
    print(
        f"  candidate {attempt.candidate}, attempt {attempt.index}: "
        f"{attempt.certificate.verdict.marker} ({duration:.1f}s)",
        flush=True,
    )


def cmd_ledger(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    ledger = Ledger(config.ledger_path)

    if args.action == "stats":
        print(f"{ledger.path}: {ledger.stats().format()}")
        return 0

    if args.action == "list":
        rows = list(ledger.records())
        if args.certified_only:
            rows = [r for r in rows if r.certified]
        for certificate in rows:
            print(certificate.summary())
        if not rows:
            print("(empty)")
        return 0

    problems = ledger.check_integrity()
    if problems:
        print(f"{len(problems)} integrity problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"{ledger.path}: integrity OK ({ledger.stats().format()})")
    return 0


# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="calculemus",
        description="An AI proof pipeline whose only judge is the Lean compiler.",
    )
    parser.add_argument("--version", action="version", version=f"calculemus {__version__}")
    parser.add_argument("--workspace", help="Lean workspace (default: outside the repo)")
    parser.add_argument("--ledger", help="path to the certificate ledger")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="check whether this machine can verify proofs")
    doctor.set_defaults(func=cmd_doctor)

    boot = sub.add_parser("bootstrap", help="print the commands that build the verifier")
    boot.set_defaults(func=cmd_bootstrap)

    verify = sub.add_parser("verify", help="compile and audit an existing Lean file")
    verify.add_argument("file")
    verify.add_argument(
        "--declaration",
        help="qualified theorem/lemma name (required if the file contains more than one)",
    )
    verify.add_argument(
        "--timeout",
        type=_positive_float,
        help="seconds before the compile is killed",
    )
    verify.add_argument(
        "--json",
        action="store_true",
        help="print only the certificate as JSON",
    )
    verify.add_argument(
        "--no-axiom-check",
        action="store_true",
        help="do not append `#print axioms` (the audit will then reject)",
    )
    verify.add_argument(
        "--allow-native-decide",
        action="store_true",
        help="allow proofs that trust native compiled execution, not only Lean's kernel",
    )
    verify.set_defaults(func=cmd_verify)

    prove = sub.add_parser("prove", help="run the draft-compile-repair loop over problems")
    prove.add_argument("problems", help="problem file or directory")
    prove.add_argument("--id", action="append", help="only this problem id (repeatable)")
    backend = prove.add_mutually_exclusive_group()
    backend.add_argument("--provider", help="anthropic | command")
    prove.add_argument("--model", help="model id, e.g. claude-opus-5")
    backend.add_argument(
        "--replay",
        help="file of canned responses (offline, deterministic)",
    )
    prove.add_argument(
        "--attempts",
        type=_positive_int,
        help="repair rounds per candidate",
    )
    prove.add_argument(
        "--candidates",
        type=_positive_int,
        help="independent attempts per problem",
    )
    prove.add_argument("--timeout", type=_positive_float)
    prove.add_argument(
        "--allow-native-decide",
        action="store_true",
        help="allow proofs that trust native compiled execution, not only Lean's kernel",
    )
    prove.add_argument(
        "--quiet",
        action="store_true",
        help="hide per-attempt progress",
    )
    prove.add_argument("--no-ledger", action="store_true", help="do not record certificates")
    prove.set_defaults(func=cmd_prove)

    led = sub.add_parser("ledger", help="inspect the certificate ledger")
    led.add_argument("action", choices=["stats", "list", "verify"])
    led.add_argument("--certified-only", action="store_true")
    led.set_defaults(func=cmd_ledger)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except CalculemusError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
