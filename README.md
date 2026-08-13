# calculemus

**An AI proof pipeline whose only judge is the Lean compiler.**

> *"Quando orientur controversiae, non magis disputatione opus erit inter duos
> philosophos, quam inter duos computistas. Sufficiet enim calamos in manus
> sumere sedereque ad abacos, et sibi mutuo dicere: **calculemus!**"*
>
> — Leibniz, 1685: when a dispute arises, two philosophers should need no more
> argument than two accountants. Let us calculate.

Leibniz's *characteristica universalis* had three parts: a perfect logical
language, an encyclopedia of everything established in it, and an engine that
mechanically derives new truths. He thought a few people could build it in five
years. He was off by roughly three and a half centuries — but Lean is the
language, Mathlib is the encyclopedia, and a language model in a repair loop is
a plausible engine.

This repository is those three parts wired together, plus a fourth that Leibniz
did not need and we very much do.

---

## The problem this exists to solve

A Lean file whose proof is `sorry` **compiles successfully and exits 0.** Lean
reports the incomplete proof as a *warning*, not an error:

```
Main.lean:4:2: warning: declaration uses 'sorry'
```

So the naive pipeline — *ask a model for a proof, run the compiler, check the
exit code* — will confidently tell you it has proved the Riemann hypothesis.
This is not a hypothetical: it is the single most common false positive in
AI theorem proving, and there are several more ways to get a green checkmark
without proving anything.

`calculemus` treats "it compiled" and "it is proved" as different questions,
in different modules, with different types. A proof is **certified** only if:

1. the compiler accepted it, and
2. no static rule fired (`sorry`, `admit`, `axiom`, `#exit`,
   `debug.skipKernelTC`, `native_decide`, `unsafe`, `@[implemented_by]`,
   an unterminated block comment that would swallow the axiom check…), and
3. the kernel's own `#print axioms` report exists and lists nothing outside
   `propext`, `Classical.choice`, `Quot.sound`, and
4. for generated proofs, the compiled source is exactly the file assembled from
   the human-fixed statement and the model's proof body.

Point 4 is structural rather than defensive. The model sees the fixed theorem
but is never asked to return or rewrite it — it returns **only the text that
follows `:=`**, and `Problem.assemble` builds the file around it. "It proved a
different, easier theorem" is blocked by construction and checked again during
certification.

---

## Status — what has actually been run

This is an alpha. The following is precise about what is verified and what is
not, because a project about verification should not overstate itself.

| Component | State |
|---|---|
| Diagnostics and compile driver | Working with an injected compiler, including Windows paths, project options, and unstructured failures. |
| Audit and certification | Working, including exact axiom-output correlation, namespace support, statement locking, and the `sorry`-compiles-clean regression. |
| Prover loop and ledger | Working end to end with replayed model responses, accurate run totals, and consistency/invariant checks. |
| CLI | Working: `doctor`, `bootstrap`, `verify`, `prove`, `ledger`. |
| **Against a real Lean toolchain** | **Not yet run.** Lean is not installed on the development machine. An opt-in integration test and a manual GitHub Actions workflow now exercise both a valid proof and a rejected `sorry` once a Mathlib workspace is available. |
| Anthropic provider | Written, not exercised against the live API (no key configured). |

**The offline suite passes with 80% coverage, `ruff` is clean, and none of that
tells you the end-to-end path works.** It tells you the logic that will judge the compiler's output is
correct. The first real run is the next milestone; see
[CHANGELOG.md](CHANGELOG.md) for what changes when it happens.

---

## Install

```bash
pip install -e ".[dev]"
```

To use the Anthropic backend as well, install its optional SDK:

```bash
pip install -e ".[dev,anthropic]"
```

The core package is **standard library only** — deliberately. Nothing in the
verify/audit path should depend on a package we don't control.

Then build the verifier (this is the multi-gigabyte step):

```bash
bash scripts/bootstrap_lean.sh
```

```powershell
powershell -File scripts/bootstrap_lean.ps1
```

Or print the commands and run them yourself:

```bash
calculemus bootstrap
```

The Lean workspace is created **outside this repository** (defaulting to
`%LOCALAPPDATA%\calculemus\workspace` or `~/.local/share/calculemus/workspace`)
because a built Mathlib is gigabytes of `.olean` files and this repo may well
live in a cloud-synced folder. Override with `CALCULEMUS_WORKSPACE`.

The certificate ledger also defaults outside the repository, under the same
platform data directory. Set `CALCULEMUS_LEDGER` or pass `--ledger` to choose a
different file.

Check where you stand at any time:

```bash
calculemus doctor
```

---

## Use

### Audit a Lean file someone sent you

This works standalone and is useful on its own: find out whether a proof is
complete without reading it.

```bash
calculemus verify path/to/proof.lean
```

```
PASS   path/to/proof.lean :: declaration  [axioms: propext, Classical.choice, Quot.sound]
  checked by: leanprover/lean4:v4.32.1 mathlib@0123456789ab
```

`calculemus` appends its own `#print axioms` for the declaration being checked.
If a file contains more than one theorem or lemma, select one explicitly with
`--declaration Namespace.name`; the CLI will not silently certify only part of a
file. Exit code is 0 for certified, 1 for anything else.

### Prove a problem

```bash
calculemus prove bench/problems/starter.json --provider anthropic --model claude-opus-5
```

Each problem runs a draft → compile → read errors → repair loop
(`--attempts`, default 4), optionally across several independent
`--candidates`. Every outcome — certified, rejected, or failed — is appended to
the ledger.

### Run the loop offline

The whole pipeline runs with no network and no API key, which is how the tests
work and the honest way to demo it:

```console
calculemus prove bench/problems/starter.json --id add_zero --replay bench/replays/add_zero.txt
```

The checked-in response proves one starter problem deterministically. It still
needs the Lean workspace from the install step: only the model call is replayed;
the proof is compiled and audited normally.

### Inspect the encyclopedia

```bash
calculemus ledger stats
calculemus ledger list --certified-only
calculemus ledger verify     # recompute every hash
```

---

## Model backends

| Provider | Notes |
|---|---|
| `anthropic` | Messages API. Note there is deliberately **no temperature knob**: `temperature` is removed on Claude Opus 5 and returns a 400. Variation across candidates comes from the prompt. |
| `command` | Shell out to any CLI that reads a prompt on stdin — `ollama run …`, llama.cpp, a research model behind a script. |
| `replay` | Canned responses. Deterministic, offline, free. |

The pipeline is indifferent to which one produced a proof, because the kernel
is.

`prove` requires an explicit backend: pass `--provider anthropic`, configure
`CALCULEMUS_PROVIDER`, or use `--replay PATH`. This avoids spending money or
selecting an empty demo backend by accident.

---

## What this does not do

Stated plainly, because the gap between these two lists is where every
overclaim about AI mathematics lives.

- **It cannot tell you the formal statement means what the English says.**
  `Irrational (Real.sqrt 2)` is checkable; "the square root of two is
  irrational" is a human judgement about a translation. Every `Problem` carries
  an `informal` field for exactly this reason — it is never sent to the
  compiler, it exists so a person can check the formalisation. This is the
  irreducible human step, and no amount of green checkmarks removes it.
- **It does not make hard theorems easy.** The starter problems are warm-ups
  with one-line Mathlib proofs. Nothing here claims a research result.
- **Certified ≠ interesting.** The audit checks that a proof is a proof. Whether
  the theorem is worth proving is not a machine-checkable property.
- **The trusted base is not zero.** You are trusting Lean's kernel, Mathlib's
  definitions, and the elaborator. The audit shrinks the gap between "the build
  passed" and "the kernel checked a complete proof from the standard axioms";
  it does not eliminate trust, it relocates it somewhere small and public.

---

## Design decisions worth knowing

- **The model never writes the statement.** Statement drift is structurally
  impossible rather than diff-detected. (`problem.py`)
- **`ok` means "the compiler exited cleanly", nothing more.** It is a property
  of `CompileResult`; certification is a property of `Certificate`. Keeping them
  in separate types is what stops the confusion spreading. (`lean/runner.py`,
  `audit/certificate.py`)
- **The subprocess call is injected**, so the entire pipeline is testable in CI
  without a 5 GB Mathlib build.
- **Every certificate records the toolchain and Mathlib revision** it was
  checked against. Mathlib changes daily; a certificate that doesn't say what
  checked it is a claim, not evidence.
- **The ledger is append-only and hash-checked.** `ledger verify` recomputes
  every source and statement hash — it catches the obvious forgery of editing a
  recorded proof while keeping the verdict.
- **Output is ASCII.** A checkmark raises `UnicodeEncodeError` on a Windows
  console using a legacy code page, and taking down a run over a decoration is
  a bad trade.

---

## Contributing

The most valuable contributions right now, roughly in order:

1. **New audit rules.** If you know another way to make Lean emit a green
   checkmark without proving the theorem, that is a bug report and a test.
2. **The first real end-to-end run**, with the output pasted into an issue —
   including the parts that go wrong.
3. **Harder benchmark problems**, with the informal statement written carefully
   enough that a reader can check the formalisation.

## License

MIT — see [LICENSE](LICENSE).
