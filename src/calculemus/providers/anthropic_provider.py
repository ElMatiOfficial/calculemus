"""Anthropic backend.

Two things here are easy to get wrong from memory and are load-bearing:

1. `temperature` (and `top_p`/`top_k`) are **removed** on Claude Opus 5 and
   return a 400. There is deliberately no temperature knob on this provider —
   variation across candidates comes from the prompt, not from sampling.
2. The SDK resolves credentials itself (`ANTHROPIC_API_KEY`, then
   `ANTHROPIC_AUTH_TOKEN`, then an `ant auth login` profile), so we construct
   the client bare rather than demanding an env var that may not be how the
   user authenticates.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..errors import ProviderError
from .base import Message

#: Adaptive thinking is on by default on Opus 5, which is what we want for
#: proof search: the model reasons before committing to a tactic block.
DEFAULT_MODEL = "claude-opus-5"


class AnthropicProvider:
    """Calls the Messages API."""

    name = "anthropic"

    def __init__(self, model: str = DEFAULT_MODEL, *, effort: str = "") -> None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise ProviderError(
                "the `anthropic` package is not installed. "
                "Install it with: pip install 'calculemus[anthropic]'"
            ) from exc

        self._anthropic = anthropic
        self.model = model or DEFAULT_MODEL
        self.effort = effort
        try:
            self._client = anthropic.Anthropic()
        except Exception as exc:  # pragma: no cover - depends on environment
            raise ProviderError(f"could not construct the Anthropic client: {exc}") from exc

    def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        max_tokens: int = 16000,
    ) -> str:
        kwargs: dict[str, object] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}

        try:
            response = self._client.messages.create(**kwargs)  # type: ignore[arg-type]
        except self._anthropic.APIStatusError as exc:
            raise ProviderError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except self._anthropic.APIConnectionError as exc:
            raise ProviderError(f"could not reach the Anthropic API: {exc}") from exc

        # Check the stop reason before touching content: on a refusal the
        # content list can be empty, and indexing it would raise something
        # far less informative than this.
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise ProviderError(
                "the model declined this request"
                + (f" (category: {category})" if category else "")
            )

        return "".join(
            block.text for block in response.content if getattr(block, "type", "") == "text"
        )
