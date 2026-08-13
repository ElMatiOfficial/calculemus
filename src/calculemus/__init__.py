"""calculemus — an AI proof pipeline whose only judge is the Lean compiler.

    "Quando orientur controversiae, non magis disputatione opus erit inter duos
     philosophos, quam inter duos computistas. Sufficiet enim calamos in manus
     sumere sedereque ad abacos, et sibi mutuo dicere: calculemus!"
                                                        — Leibniz, 1685

The three parts Leibniz described, and the fourth one he did not need:

    lean/      the perfect language      — Lean 4 + Mathlib
    ledger/    the encyclopedia          — append-only certified results
    prover/    the engine of reason      — a model in a repair loop
    audit/     the trust boundary        — because a build that passes is not
                                           the same thing as a theorem proved
"""

from ._version import __version__
from .audit import Auditor, Certificate, Verdict
from .config import STANDARD_AXIOMS, Config
from .errors import CalculemusError
from .lean import CompileResult, LeanRunner
from .ledger import Ledger
from .problem import Problem, load_problem_dir, load_problems
from .prover import ProofRun, Prover

__all__ = [
    "Auditor",
    "CalculemusError",
    "Certificate",
    "CompileResult",
    "Config",
    "LeanRunner",
    "Ledger",
    "ProofRun",
    "Problem",
    "Prover",
    "STANDARD_AXIOMS",
    "Verdict",
    "__version__",
    "load_problem_dir",
    "load_problems",
]
