# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Not yet done — the honest list

- **No run against a real Lean toolchain.** Every test injects the subprocess
  call. The parsing and audit logic is exercised against realistic compiler
  output, but no `.lean` file has been compiled by this code yet. When that
  first run happens, what it revealed goes here — including whatever turns out
  to be wrong.
- **The Anthropic provider has not been exercised against the live API.**

### Changed

- Bootstrap now pins Mathlib and its matching Lean toolchain to `v4.32.1` by
  default. Set `CALCULEMUS_MATHLIB_RELEASE` to make an explicit alternative
  choice.
- Verification correlates the axiom report with the exact appended
  `#print axioms` command, including declarations inside namespaces.
- The compiler now runs through `lake lean`, preserving project options, then
  explicitly enforces kernel checking and trust level zero. Those effective
  verifier arguments are recorded in every new certificate.
- Multi-declaration files require an explicit `--declaration`; candidate,
  attempt, and elapsed-time totals are recorded consistently in the ledger.
- Certificate schema v2 records the exact allowed-axiom and native-execution
  policy; ledger integrity checks now validate certified dependencies against it.
- Expected malformed inputs now produce concise CLI errors instead of Python
  tracebacks.

## [0.1.0] - 2026-08-13

Initial version. The pipeline exists end to end in code; see the status table
in the README for what is verified and what is not.

### Added

- **Verifier** (`calculemus.lean`) — a compile driver that runs
  `lake env lean` inside a Lake workspace and parses the output into structured
  diagnostics. The subprocess call is injected so the pipeline is testable
  without a Lean toolchain. Handles Windows drive-letter paths, multi-line goal
  states, and UTF-8 goal output (which crashes on a default Windows code page
  if you don't ask for it explicitly).
- **Audit layer** (`calculemus.audit`) — the reason this project exists.
  A file whose proof is `sorry` compiles and exits 0, so "the build passed" is
  not a safe proxy for "the theorem is proved". Certification requires: a clean
  compile, no static-rule violation, an axiom report from the kernel listing
  nothing outside `propext` / `Classical.choice` / `Quot.sound`, and a
  byte-identical statement.
  - Static rules for `sorry`, `sorryAx`, `admit`, `axiom` declarations,
    `#exit`, `debug.skipKernelTC`, `unsafe`, `@[implemented_by]`, `@[extern]`,
    `Lean.ofReduceBool`, and `native_decide` (refused by default — it trusts
    the compiler and the machine, not just the kernel).
  - Comment and string masking, so `-- sorry` in a comment is not a violation
    and an unterminated `/-` — which would swallow the appended axiom check —
    is a fatal one.
  - Warnings, not failures, for `maxHeartbeats 0`, `autoImplicit true`, and
    `partial def`.
- **Statement lock** (`calculemus.problem`) — the model returns only the text
  after `:=`; the file is assembled around it. Statement drift is impossible by
  construction rather than detected by diffing. Statements containing `:=` or
  `sorry` are refused at load time.
- **Prover** (`calculemus.prover`) — a draft → compile → audit → repair loop
  with bounded attempts and optional independent candidates. Compiler errors
  and audit reasons are fed back with the line-numbered source.
- **Providers** (`calculemus.providers`) — `anthropic` (Messages API; no
  `temperature`, which returns a 400 on Claude Opus 5), `command` (any CLI on
  stdin, for local and open models), and `replay` (deterministic, offline).
- **Ledger** (`calculemus.ledger`) — append-only JSON Lines. Each record carries
  the full source, its SHA-256, the verdict, the axioms, and the Lean toolchain
  plus Mathlib revision that checked it. `ledger verify` recomputes every hash
  and catches a hand-edited record.
- **CLI** — `doctor`, `bootstrap`, `verify`, `prove`, `ledger`. ASCII output,
  because a checkmark raises `UnicodeEncodeError` on a legacy Windows console.
- **Bootstrap scripts** for POSIX and Windows. They create the Lean workspace
  *outside* the repository: a built Mathlib is gigabytes of `.olean` files and
  this repo may live in a cloud-synced folder.
- 99 tests and a CI workflow running `ruff` and `pytest` on Python 3.10–3.13.

[Unreleased]: https://github.com/ElMatiOfficial/calculemus/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/ElMatiOfficial/calculemus/releases/tag/v0.1.0
