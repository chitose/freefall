import asyncio

import pytest

from freefall import secrets
from freefall.config import load_config
from freefall.providers import get_provider
from freefall.providers import anthropic as anth
from freefall.providers.base import Message


def test_anthropic_compatible_uses_its_own_url_and_key(monkeypatch):
    monkeypatch.setattr(secrets, "keyring_get", lambda v: None)
    monkeypatch.setenv("ANTHROPIC_COMPATIBLE_API_KEY", "k-compat")
    monkeypatch.setenv("FREEFALL_ANTHROPIC_COMPATIBLE_BASE_URL", "https://gw.example/v1/")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    p = get_provider("anthropic-compatible:glm-5v", load_config(None, {}))
    assert p.name == "anthropic-compatible:glm-5v"
    assert p.base_url == "https://gw.example/v1"
    seen = {}

    async def fake_sse(url, headers, payload, timing, base_url):
        seen.update(url=url, headers=headers, model=payload["model"])
        yield {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "ok"}}
        yield {"type": "message_stop"}

    monkeypatch.setattr(anth, "sse_json", fake_sse)

    async def go():
        return [c async for c in p.stream([Message("user", "hi")])]

    assert asyncio.run(go()) == ["ok"]
    assert seen["url"] == "https://gw.example/v1/messages" and seen["model"] == "glm-5v"
    assert seen["headers"]["x-api-key"] == "k-compat"
    assert seen["headers"]["authorization"] == "Bearer k-compat"


def test_official_anthropic_sends_no_bearer(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k-official")
    p = get_provider("anthropic:claude-haiku-5-5", load_config(None, {}))
    assert p.base_url == "https://api.anthropic.com/v1" and p.name == "anthropic:claude-haiku-5-5"
    seen = {}

    async def fake_sse(url, headers, payload, timing, base_url):
        seen.update(headers=headers)
        yield {"type": "message_stop"}

    monkeypatch.setattr(anth, "sse_json", fake_sse)

    async def go():
        return [c async for c in p.stream([Message("user", "hi")])]

    asyncio.run(go())
    assert "authorization" not in seen["headers"]


def test_compatible_without_base_url_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("FREEFALL_ANTHROPIC_COMPATIBLE_BASE_URL", raising=False)
    p = get_provider("anthropic-compatible:m", load_config(None, {}))

    async def go():
        return [c async for c in p.stream([Message("user", "hi")])]

    with pytest.raises(Exception, match="no base URL"):
        asyncio.run(go())


def test_keyring_fallback_after_env(monkeypatch):
    monkeypatch.delenv("OPENAI_COMPATIBLE_API_KEY", raising=False)
    monkeypatch.setattr(secrets, "keyring_get", lambda v: "from-keyring" if v == "openai-compatible" else None)
    cfg = load_config(None, {})
    assert cfg.api_key("openai-compatible") == "from-keyring"
    assert cfg.api_key_source("openai-compatible") == "keyring"
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "from-env")
    assert cfg.api_key("openai-compatible") == "from-env"


def test_base_urls_from_toml(tmp_path, monkeypatch):
    monkeypatch.delenv("FREEFALL_OPENAI_COMPATIBLE_BASE_URL", raising=False)
    f = tmp_path / "config.toml"
    f.write_text('provider = "openai-compatible:qwen3-vl"\n[base_urls]\n"openai-compatible" = "https://llm.lan/v1"\n')
    cfg = load_config(f, {})
    assert cfg.provider == "openai-compatible:qwen3-vl"
    assert cfg.base_url("openai-compatible") == "https://llm.lan/v1"


def test_thinking_off_reaches_both_payloads():
    cfg = load_config(None, {"thinking": "off"})
    oc = get_provider("openai-compatible:m", cfg)
    assert oc.payload([Message("user", "hi")], [], 50)["thinking"] == {"type": "disabled"}
    assert "thinking" not in get_provider("openai-compatible:m", load_config(None, {})).payload(
        [Message("user", "hi")], [], 50)
    assert get_provider("anthropic-compatible:m", cfg).thinking == "off"
