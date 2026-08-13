from __future__ import annotations

import pytest

from calculemus.config import Config
from calculemus.errors import ConfigError, ProviderError
from calculemus.providers.base import get_provider


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lean_timeout_s", 0),
        ("max_attempts", -1),
        ("candidates", 0),
        ("lean_timeout_s", float("nan")),
        ("lean_timeout_s", float("inf")),
    ],
)
def test_config_rejects_non_positive_limits(field, value):
    with pytest.raises(ConfigError, match="greater than zero"):
        Config(**{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_attempts", 1.5),
        ("max_attempts", None),
        ("max_attempts", True),
        ("candidates", False),
        ("lean_timeout_s", None),
        ("lean_timeout_s", True),
        ("lean_timeout_s", 10**400),
    ],
)
def test_config_rejects_wrong_limit_types_and_overflow(field, value):
    with pytest.raises(ConfigError):
        Config(**{field: value})


def test_invalid_numeric_environment_value_is_reported(monkeypatch):
    monkeypatch.setenv("CALCULEMUS_MAX_ATTEMPTS", "many")
    with pytest.raises(ConfigError, match="CALCULEMUS_MAX_ATTEMPTS"):
        Config.from_env()


@pytest.mark.parametrize("allowed", [{"propext"}, frozenset({""}), frozenset({42})])
def test_invalid_axiom_policy_is_rejected(allowed):
    with pytest.raises(ConfigError, match="allowed_axioms"):
        Config(allowed_axioms=allowed)


def test_a_provider_must_be_selected_explicitly():
    with pytest.raises(ProviderError, match="no model provider selected"):
        get_provider("")


def test_replay_provider_requires_a_file():
    with pytest.raises(ProviderError, match="--replay PATH"):
        get_provider("replay")
