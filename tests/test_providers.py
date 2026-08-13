from __future__ import annotations

import pytest

from calculemus.errors import ProviderError
from calculemus.providers.replay import ReplayProvider


def test_replay_file_reports_malformed_json(tmp_path):
    path = tmp_path / "responses.json"
    path.write_text('["by simp",]', encoding="utf-8")

    with pytest.raises(ProviderError, match=r"responses\.json:1:\d+: invalid JSON"):
        ReplayProvider.from_file(path)


def test_replay_json_requires_strings(tmp_path):
    path = tmp_path / "responses.json"
    path.write_text('["by simp", 42]', encoding="utf-8")

    with pytest.raises(ProviderError, match="list of strings"):
        ReplayProvider.from_file(path)


def test_plain_text_replay_uses_separator_lines(tmp_path):
    path = tmp_path / "responses.txt"
    path.write_text("by simp\n---\nby ring\n", encoding="utf-8")

    provider = ReplayProvider.from_file(path)
    assert provider.responses == ["by simp", "by ring"]
