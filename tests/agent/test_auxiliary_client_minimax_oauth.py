"""Focused tests for the minimax-oauth auxiliary vision client branch.

Covers ``_build_minimax_oauth_aux_client`` and the ``minimax-oauth`` arm of
``resolve_provider_client`` — the two pieces that let auxiliary vision
resolve through MiniMax OAuth (Anthropic-compatible endpoint) instead of
silently returning ``(None, None)``.
"""

from __future__ import annotations

from agent.auxiliary_client import (
    AnthropicAuxiliaryClient,
    _build_minimax_oauth_aux_client,
    resolve_provider_client,
)

DEFAULT_MINIMAX_BASE_URL = "https://api.minimax.io/anthropic"


class TestBuildMinimaxOauthAuxClient:
    """_build_minimax_oauth_aux_client — credential + client construction."""

    def test_missing_model_returns_none(self):
        client, model = _build_minimax_oauth_aux_client("")
        assert client is None
        assert model is None

    def test_auth_unavailable_returns_none(self, monkeypatch):
        import hermes_cli.auth as auth_mod

        def _boom(**kwargs):
            raise RuntimeError("not logged into MiniMax OAuth")

        monkeypatch.setattr(auth_mod, "resolve_minimax_oauth_runtime_credentials", _boom)
        client, model = _build_minimax_oauth_aux_client("MiniMax-M3")
        assert client is None
        assert model is None

    def test_success_builds_oauth_client(self, monkeypatch):
        import agent.anthropic_adapter as adapter_mod
        import hermes_cli.auth as auth_mod

        monkeypatch.setattr(
            auth_mod,
            "resolve_minimax_oauth_runtime_credentials",
            lambda **kw: {"api_key": "test-token", "base_url": "https://api.minimax.io/anthropic"},
        )
        captured = {}

        def fake_build(token, base_url):
            captured["token"] = token
            captured["base_url"] = base_url
            return object()

        monkeypatch.setattr(adapter_mod, "build_anthropic_client", fake_build)
        client, model = _build_minimax_oauth_aux_client("MiniMax-M3")
        assert model == "MiniMax-M3"
        assert isinstance(client, AnthropicAuxiliaryClient)
        assert client.chat.completions._is_oauth is True
        assert captured == {"token": "test-token", "base_url": "https://api.minimax.io/anthropic"}

    def test_default_base_url_when_creds_omit_it(self, monkeypatch):
        import agent.anthropic_adapter as adapter_mod
        import hermes_cli.auth as auth_mod

        monkeypatch.setattr(
            auth_mod,
            "resolve_minimax_oauth_runtime_credentials",
            lambda **kw: {"api_key": "t", "base_url": ""},
        )
        captured = {}

        def fake_build(token, base_url):
            captured["token"] = token
            captured["base_url"] = base_url
            return object()

        monkeypatch.setattr(adapter_mod, "build_anthropic_client", fake_build)
        client, model = _build_minimax_oauth_aux_client("MiniMax-M3")
        assert client is not None
        assert model == "MiniMax-M3"
        assert captured["base_url"] == DEFAULT_MINIMAX_BASE_URL


class TestResolveProviderClientMinimaxOauth:
    """resolve_provider_client(provider="minimax-oauth") routing arm."""

    def test_minimax_oauth_branch_resolves_client(self, monkeypatch):
        import agent.auxiliary_client as aux

        fake_client = object()
        monkeypatch.setattr(aux, "_build_minimax_oauth_aux_client", lambda model: (fake_client, "MiniMax-M3"))
        client, model = resolve_provider_client("minimax-oauth", model="MiniMax-M3")
        assert client is fake_client
        assert model == "MiniMax-M3"

    def test_minimax_oauth_branch_missing_creds_returns_none(self, monkeypatch, caplog):
        import agent.auxiliary_client as aux

        monkeypatch.setattr(aux, "_build_minimax_oauth_aux_client", lambda model: (None, None))
        client, model = resolve_provider_client("minimax-oauth", model="MiniMax-M3")
        assert client is None
        assert model is None
