from __future__ import annotations

from types import SimpleNamespace

from calculemus.providers.base import Message
from calculemus.providers.command import CommandProvider


def test_command_provider_preserves_windows_path_backslashes(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        return SimpleNamespace(returncode=0, stdout="by simp", stderr="")

    monkeypatch.setattr("calculemus.providers.command.os.name", "nt")
    monkeypatch.setattr("calculemus.providers.command.subprocess.run", fake_run)
    provider = CommandProvider(command=r'C:\tools\model.exe --flag "two words"')

    response = provider.complete(system="system", messages=[Message("user", "prompt")])

    assert response == "by simp"
    assert seen["command"] == r'C:\tools\model.exe --flag "two words"'
