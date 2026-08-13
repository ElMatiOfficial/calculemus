"""A provider that returns canned responses in order.

Used by the test suite and by `calculemus prove --replay`, so the whole
draft→compile→audit→repair loop can be exercised deterministically with no
network, no API key, and no cost. Also the honest way to demo the pipeline:
the interesting part is what the verifier does with a proof, not where the
proof came from.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from ..errors import ProviderError
from .base import Message


class ReplayProvider:
    name = "replay"

    def __init__(self, responses: Sequence[str], model: str = "replay") -> None:
        self.responses = list(responses)
        self.model = model
        self.calls: list[tuple[str, list[Message]]] = []
        self._index = 0

    @classmethod
    def from_file(cls, path: str | Path) -> ReplayProvider:
        """Load responses from a JSON list of strings, or a plain text file
        whose responses are separated by a line containing only `---`."""
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ProviderError(f"could not read replay file {path}: {exc}") from exc
        if text.lstrip().startswith("["):
            try:
                responses = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ProviderError(
                    f"{path}:{exc.lineno}:{exc.colno}: invalid JSON: {exc.msg}"
                ) from exc
            if not isinstance(responses, list) or not all(
                isinstance(response, str) for response in responses
            ):
                raise ProviderError(f"{path}: replay JSON must be a list of strings")
        else:
            responses = [chunk.strip("\n") for chunk in text.split("\n---\n")]
        return cls(responses)

    def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        max_tokens: int = 16000,
    ) -> str:
        self.calls.append((system, list(messages)))
        if self._index >= len(self.responses):
            raise ProviderError(
                f"replay provider exhausted after {len(self.responses)} response(s); "
                "the loop asked for another completion"
            )
        response = self.responses[self._index]
        self._index += 1
        return response

    @property
    def call_count(self) -> int:
        return len(self.calls)
