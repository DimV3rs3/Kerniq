"""Unit tests: config validation."""

import pytest

from cie.config import CIEConfig
from cie.errors import ConfigurationError


def test_defaults_valid():
    cfg = CIEConfig()
    assert cfg.autonomy_mode == "assisted"


def test_invalid_mode_rejected():
    with pytest.raises(ConfigurationError):
        CIEConfig(autonomy_mode="godmode")


def test_invalid_numbers_rejected():
    with pytest.raises(ConfigurationError):
        CIEConfig(max_actions_per_task=0)
    with pytest.raises(ConfigurationError):
        CIEConfig(default_action_timeout=-1)


def test_update_validates():
    cfg = CIEConfig()
    cfg.update({"autonomy_mode": "observer", "max_actions_per_task": 5})
    assert cfg.autonomy_mode == "observer"
    assert cfg.max_actions_per_task == 5
    with pytest.raises(ConfigurationError):
        cfg.update({"autonomy_mode": "bogus"})


def test_update_ignores_unknown_keys():
    cfg = CIEConfig()
    cfg.update({"nonexistent_key": 1})
    assert not hasattr(cfg, "nonexistent_key")