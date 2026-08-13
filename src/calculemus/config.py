"""Runtime configuration.

Defaults are chosen so that a fresh clone does something sensible with no
arguments, and so that nothing large is ever written inside the repository.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field, replace
from math import isfinite
from numbers import Real
from pathlib import Path

from .errors import ConfigError

#: The three axioms every ordinary Mathlib proof is allowed to depend on.
#: Anything outside this set means the proof rests on something the Lean kernel
#: did not check for us, and is reported rather than silently accepted.
STANDARD_AXIOMS: frozenset[str] = frozenset({"propext", "Classical.choice", "Quot.sound"})


def _data_home() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base)
    xdg = os.environ.get("XDG_DATA_HOME")
    return Path(xdg) if xdg else Path.home() / ".local" / "share"


def default_workspace() -> Path:
    """Where the Lean/Mathlib build lives.

    Deliberately *outside* the repository. A built Mathlib is several gigabytes
    of `.olean` files; if the repo happens to sit in OneDrive/Dropbox/iCloud —
    which is common — putting the build inside it means the sync client tries
    to replicate the whole thing. Override with ``CALCULEMUS_WORKSPACE``.
    """
    override = os.environ.get("CALCULEMUS_WORKSPACE")
    if override:
        return Path(override).expanduser().resolve()
    return _data_home() / "calculemus" / "workspace"


def default_ledger() -> Path:
    override = os.environ.get("CALCULEMUS_LEDGER")
    if override:
        return Path(override).expanduser().resolve()
    return _data_home() / "calculemus" / "ledger" / "certificates.jsonl"


def _env_float(name: str, fallback: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return fallback
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc


def _env_int(name: str, fallback: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return fallback
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc


@dataclass(frozen=True)
class Config:
    """Everything the pipeline needs to know about this machine."""

    workspace: Path = field(default_factory=default_workspace)
    ledger_path: Path = field(default_factory=default_ledger)

    #: Executable used to enter the Lake environment. Kept as a plain string so
    #: it can point at a wrapper or an absolute path.
    lake: str = "lake"

    #: Hard wall-clock cap on a single Lean invocation. Elaboration can diverge;
    #: a proof search that hangs forever is worse than one that fails.
    lean_timeout_s: float = 300.0

    #: How many draft→compile→repair rounds a single problem gets.
    max_attempts: int = 4

    #: Independent proof attempts per problem (each gets `max_attempts` rounds).
    candidates: int = 1

    #: `native_decide` closes goals by *running compiled code* and trusting the
    #: result. It is sound only if you also trust the Lean compiler, the C
    #: toolchain, and the machine. That is a much larger trusted base than the
    #: kernel, so it is refused unless explicitly enabled.
    allow_native_decide: bool = False

    allowed_axioms: frozenset[str] = STANDARD_AXIOMS

    provider: str = ""
    model: str = ""

    def __post_init__(self) -> None:
        timeout = self.lean_timeout_s
        try:
            normalized_timeout = float(timeout)
        except (TypeError, ValueError, OverflowError):
            normalized_timeout = float("nan")
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, Real)
            or not isfinite(normalized_timeout)
            or normalized_timeout <= 0
        ):
            raise ConfigError(
                f"lean_timeout_s must be a finite number greater than zero, got {timeout!r}"
            )
        object.__setattr__(self, "lean_timeout_s", normalized_timeout)

        for name in ("max_attempts", "candidates"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ConfigError(f"{name} must be an integer greater than zero, got {value!r}")

        if not isinstance(self.allowed_axioms, frozenset) or any(
            not isinstance(axiom, str) or not axiom for axiom in self.allowed_axioms
        ):
            raise ConfigError("allowed_axioms must be a frozenset of non-empty strings")

    def with_(self, **changes: object) -> Config:
        """Return a copy with fields replaced (the frozen-dataclass idiom)."""
        return replace(self, **changes)  # type: ignore[arg-type]

    @classmethod
    def from_env(cls) -> Config:
        return cls(
            workspace=default_workspace(),
            ledger_path=default_ledger(),
            lake=os.environ.get("CALCULEMUS_LAKE", "lake"),
            lean_timeout_s=_env_float("CALCULEMUS_LEAN_TIMEOUT", 300.0),
            max_attempts=_env_int("CALCULEMUS_MAX_ATTEMPTS", 4),
            candidates=_env_int("CALCULEMUS_CANDIDATES", 1),
            allow_native_decide=os.environ.get("CALCULEMUS_ALLOW_NATIVE_DECIDE") == "1",
            provider=os.environ.get("CALCULEMUS_PROVIDER", ""),
            model=os.environ.get("CALCULEMUS_MODEL", ""),
        )

    @property
    def scratch_dir(self) -> Path:
        """Where candidate files are written. Must live inside the workspace so
        that Lake resolves `import Mathlib` the same way it would for any other
        file in the project."""
        return self.workspace / "scratch"
