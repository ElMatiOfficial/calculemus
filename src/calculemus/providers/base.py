"""The model backend interface.

Kept deliberately narrow — one method, strings in and strings out. The pipeline
should not care whether the proof came from a frontier model, a local 7B, or a
file of canned responses, because the compiler judges them all identically.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class Message:
    role: str  # "user" | "assistant"
    content: str


@runtime_checkable
class Provider(Protocol):
    """Anything that can turn a conversation into a completion."""

    name: str
    model: str

    def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        max_tokens: int = 16000,
    ) -> str: ...


def get_provider(name: str, model: str = "") -> Provider:
    """Construct a provider by name.

    Imports are deferred so that `calculemus verify` works on a machine with no
    model SDK installed at all.
    """
    name = (name or "").lower()
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(model=model or "claude-opus-5")
    if name == "command":
        from .command import CommandProvider

        return CommandProvider(model=model)
    if name == "replay":
        from ..errors import ProviderError

        raise ProviderError("the replay provider needs a response file; use `--replay PATH`")
    from ..errors import ProviderError

    if not name:
        raise ProviderError(
            "no model provider selected; pass `--provider anthropic`, set "
            "CALCULEMUS_PROVIDER, or use `--replay PATH` for an offline run"
        )
    raise ProviderError(f"unknown provider {name!r} (expected: anthropic, command, replay)")
