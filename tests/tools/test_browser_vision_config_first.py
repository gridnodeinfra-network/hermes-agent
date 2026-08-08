"""Tests for config-first auxiliary model resolution in browser_tool.py.

Covers the browser-side gap of upstream issue #14693: tool-layer helpers must
prefer `auxiliary.<task>.model` from config.yaml over the legacy
`AUXILIARY_*_MODEL` env vars, so a running gateway picks up config changes
instead of routing through stale env overrides. Mirrors the #57651 pattern
already used by vision_analyze.
"""

import os
from unittest.mock import patch

import pytest


def _reset_module_cache():
    """None needed — helpers read config/env per call, no module cache."""
    return


@pytest.fixture(autouse=True)
def _clean_env():
    """Start every test with the env vars unset."""
    _reset_module_cache()
    old = {
        "AUXILIARY_VISION_MODEL": os.environ.pop("AUXILIARY_VISION_MODEL", None),
        "AUXILIARY_WEB_EXTRACT_MODEL": os.environ.pop("AUXILIARY_WEB_EXTRACT_MODEL", None),
    }
    yield
    for k, v in old.items():
        if v is not None:
            os.environ[k] = v
        else:
            os.environ.pop(k, None)


def _config_with_model(task: str, model: str):
    """A config dict shaped like load_config() output for one auxiliary task."""
    return {"auxiliary": {task: {"provider": "openai-codex", "model": model}}}


def _config_empty():
    return {"auxiliary": {"vision": {}, "web_extract": {}}}


class TestGetVisionModel:
    def test_config_model_beats_stale_env(self):
        """config.yaml model wins over a stale AUXILIARY_VISION_MODEL."""
        import tools.browser_tool as bt

        os.environ["AUXILIARY_VISION_MODEL"] = "stale-env-model"
        with patch("hermes_cli.config.load_config", return_value=_config_with_model("vision", "gpt-5.6-sol")):
            assert bt._get_vision_model() == "gpt-5.6-sol"

    def test_env_model_works_when_config_empty(self):
        """Env var still resolves when config.yaml has no auxiliary.vision.model."""
        import tools.browser_tool as bt

        os.environ["AUXILIARY_VISION_MODEL"] = "env-only-model"
        with patch("hermes_cli.config.load_config", return_value=_config_empty()):
            assert bt._get_vision_model() == "env-only-model"

    def test_neither_configured_returns_none(self):
        """No config model and no env var → None (centralized auto chain decides)."""
        import tools.browser_tool as bt

        with patch("hermes_cli.config.load_config", return_value=_config_empty()):
            assert bt._get_vision_model() is None

    def test_config_load_failure_falls_back_to_env(self):
        """If load_config raises, env var is the fallback, not a crash."""
        import tools.browser_tool as bt

        os.environ["AUXILIARY_VISION_MODEL"] = "fallback-model"
        with patch("hermes_cli.config.load_config", side_effect=RuntimeError("boom")):
            assert bt._get_vision_model() == "fallback-model"


class TestGetExtractionModel:
    def test_config_model_beats_stale_env(self):
        """web_extract config model wins over stale env."""
        import tools.browser_tool as bt

        os.environ["AUXILIARY_WEB_EXTRACT_MODEL"] = "stale-extract"
        with patch("hermes_cli.config.load_config", return_value=_config_with_model("web_extract", "extract-v2")):
            assert bt._get_extraction_model() == "extract-v2"

    def test_env_works_when_config_empty(self):
        import tools.browser_tool as bt

        os.environ["AUXILIARY_WEB_EXTRACT_MODEL"] = "env-extract"
        with patch("hermes_cli.config.load_config", return_value=_config_empty()):
            assert bt._get_extraction_model() == "env-extract"

    def test_neither_returns_none(self):
        import tools.browser_tool as bt

        with patch("hermes_cli.config.load_config", return_value=_config_empty()):
            assert bt._get_extraction_model() is None


class TestBrowserVisionRoutesThroughConfig:
    def test_browser_vision_model_resolves_from_config(self):
        """browser_vision's model picker resolves openai-codex/gpt-5.6-sol from
        config.yaml — the exact routing needed for the live gateway."""
        import tools.browser_tool as bt

        with patch(
            "hermes_cli.config.load_config",
            return_value=_config_with_model("vision", "gpt-5.6-sol"),
        ):
            model = bt._get_vision_model()
            assert model == "gpt-5.6-sol"
            assert model != "stale-env-model"

    def test_browser_vision_model_none_when_unconfigured(self):
        """No config, no env → None; centralized router picks the provider."""
        import tools.browser_tool as bt

        with patch("hermes_cli.config.load_config", return_value=_config_empty()):
            assert bt._get_vision_model() is None
