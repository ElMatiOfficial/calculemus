# Benchmark problems

`starter.json` holds six warm-up problems. They are **not** a benchmark result
and no claim is attached to them: each has a short proof available from
Mathlib, and they exist so the pipeline has something to run end to end.

`replays/add_zero.txt` is a deterministic response for the first problem. After
bootstrapping Lean, run it with:

```console
calculemus prove bench/problems/starter.json --id add_zero --replay bench/replays/add_zero.txt
```

Every problem has two halves that do different jobs:

- `statement` — the formal goal. Fixed by a human before the model runs, and
  never shown to the model as something it may edit. This is what gets
  certified.
- `informal` — what the statement is supposed to *mean*. Never sent to the
  compiler. It exists so a reader can check that the formalisation says what it
  claims to say.

That second field is the part no machine checks. `theorem foo : True` is
trivially certifiable and says nothing; the only defence against a formalisation
that quietly means something weaker than its English gloss is a person reading
both. Write the `informal` field carefully.

## Adding a problem

```json
{
  "id": "short_stable_id",
  "statement": "theorem calc_something (n : ℕ) : ...",
  "informal": "One sentence a mathematician would recognise.",
  "preamble": "import Mathlib\n",
  "tags": ["number-theory"],
  "source": "where this came from"
}
```

Rules enforced at load time:

- The statement must start with `theorem` or `lemma` and have a **name** —
  anonymous `example`s cannot be audited, because `#print axioms` needs
  something to point at.
- The statement must not contain `:=`. It has to be proof-free; everything
  after `:=` is the model's job. Put local definitions in the `preamble` as
  top-level `def`s instead.
- The statement must not contain `sorry`.

The `preamble` is part of the problem's fingerprint, not just scenery: a
preamble that redefines a symbol can turn a hard theorem into a trivial one, so
a certificate that pinned only the statement would be forgeable.
