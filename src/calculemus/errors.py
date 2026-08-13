"""Exception hierarchy.

Every failure that is *expected* in normal operation — a proof that does not
compile, a model that returns nonsense — is data, not an exception. Exceptions
here are reserved for the environment being wrong.
"""

from __future__ import annotations


class CalculemusError(Exception):
    """Base class for every error this package raises deliberately."""


class WorkspaceError(CalculemusError):
    """The Lean workspace is missing, incomplete, or not a Lake project."""


class ToolchainError(CalculemusError):
    """`lake`/`lean` could not be found or could not be run."""


class ConfigError(CalculemusError):
    """A command-line option or environment setting is invalid."""


class ProblemError(CalculemusError):
    """A problem definition is malformed.

    Raised, in particular, when a statement contains ``:=``. The whole safety
    argument of this pipeline rests on the statement being proof-free and
    supplied by a human, so we refuse to guess.
    """


class ProviderError(CalculemusError):
    """A model backend could not be constructed or failed irrecoverably."""


class LedgerError(CalculemusError):
    """The certificate ledger is corrupt or could not be written."""
