"""Shell out to any CLI that reads a prompt on stdin and writes to stdout.

This is the open-source escape hatch: `ollama run deepseek-r1`, a local
llama.cpp server wrapper, a research model behind a script. The pipeline treats
its output exactly like a frontier model's, because the Lean kernel does.

    CALCULEMUS_PROVIDER=command CALCULEMUS_COMMAND="ollama run deepseek-r1"
"""

from __future__ import annotations

import os
import shlex
import subprocess
from collections.abc import Sequence

from ..errors import ProviderError
from .base import Message


class CommandProvider:
    name = "command"

    def __init__(self, command: str = "", model: str = "", timeout_s: float = 600.0) -> None:
        self.command = command or os.environ.get("CALCULEMUS_COMMAND", "")
        if not self.command:
            raise ProviderError(
                "the command provider needs a command: set CALCULEMUS_COMMAND, "
                'e.g. CALCULEMUS_COMMAND="ollama run deepseek-r1"'
            )
        self.model = model or self.command.split()[0]
        self.timeout_s = timeout_s

    def complete(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        max_tokens: int = 16000,
    ) -> str:
        prompt = system.strip() + "\n\n"
        prompt += "\n\n".join(f"[{m.role}]\n{m.content}" for m in messages)

        command: str | list[str]
        if os.name == "nt":
            # Windows' CreateProcess accepts a command-line string and lets
            # the child runtime apply the platform's quoting rules. shlex's
            # non-POSIX mode keeps quote characters in argv instead.
            command = self.command
        else:
            command = shlex.split(self.command)

        try:
            completed = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_s,
                check=False,
            )
        except FileNotFoundError as exc:
            raise ProviderError(f"could not run {self.command!r}: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ProviderError(f"{self.command!r} timed out after {self.timeout_s:g}s") from exc

        if completed.returncode != 0:
            raise ProviderError(
                f"{self.command!r} exited {completed.returncode}: "
                f"{(completed.stderr or '').strip()[:400]}"
            )
        return completed.stdout
