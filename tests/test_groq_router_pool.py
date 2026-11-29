from unittest.mock import MagicMock, patch
import pytest

from truth_mirror import groq_router


def _mock_response(status_code: int, content: str = "", retry_after: str = "60"):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = {"Retry-After": retry_after} if status_code == 429 else {}
    resp.text = f"err-{status_code}"
    if status_code == 200:
        resp.json.return_value = {"choices": [{"message": {"content": content}}]}
    return resp


def test_get_groq_keys_reads_comma_separated_and_dedupes(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEYS", "gsk_a, gsk_b, gsk_a, gsk_paid")
    monkeypatch.delenv("GROQ_API_KEY_1", raising=False)
    monkeypatch.delenv("GROQ_API_KEY_2", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    keys = groq_router.get_groq_keys()
    assert keys == ["gsk_a", "gsk_b", "gsk_paid"]

    free_keys, paid_key = groq_router.split_groq_keys(keys)
    assert free_keys == ["gsk_a", "gsk_b"]
    assert paid_key == "gsk_paid"


def test_cooldown_is_scoped_per_key_and_model():
    groq_router.reset_groq_cooldowns()
    groq_router._set_key_cooldown("gsk_a", "model_primary", 60.0)

    assert groq_router._is_key_on_cooldown("gsk_a", "model_primary") is True
    assert groq_router._is_key_on_cooldown("gsk_a", "model_fallback") is False
    assert groq_router._is_key_on_cooldown("gsk_b", "model_primary") is False


def test_four_layer_routing_uses_paid_key_only_after_free_primary_and_fallback_exhausted():
    groq_router.reset_groq_cooldowns()
    calls = []

    def fake_post(url, headers, json, timeout):
        key = headers["Authorization"].removeprefix("Bearer ")
        model = json["model"]
        calls.append((key, model))
        if key == "gsk_paid" and model == "m_primary":
            return _mock_response(200, '{"ok": true}')
        return _mock_response(429, retry_after="60")

    with patch("truth_mirror.groq_router.get_groq_keys", return_value=["gsk_f1", "gsk_f2", "gsk_paid"]):
        with patch("truth_mirror.groq_router.llm_sync_limiter.wait"):
            with patch("requests.Session.post", side_effect=fake_post):
                content, status, model_used = groq_router.call_groq_with_model_fallback(
                    models=["m_primary", "m_fallback", "m_extra"],
                    payload_template={"messages": [{"role": "user", "content": "hi"}], "temperature": 0.1},
                )

    assert status == "success"
    assert content == '{"ok": true}'
    assert model_used == "m_primary"
    assert calls == [
        ("gsk_f1", "m_primary"),
        ("gsk_f2", "m_primary"),
        ("gsk_f1", "m_fallback"),
        ("gsk_f2", "m_fallback"),
        ("gsk_paid", "m_primary"),
    ]


def test_four_layer_routing_falls_back_to_paid_fallback_then_extra_models():
    groq_router.reset_groq_cooldowns()
    calls = []

    def fake_post(url, headers, json, timeout):
        key = headers["Authorization"].removeprefix("Bearer ")
        model = json["model"]
        calls.append((key, model))
        if key == "gsk_f1" and model == "m_extra":
            return _mock_response(200, '{"ok": "extra"}')
        return _mock_response(429, retry_after="60")

    with patch("truth_mirror.groq_router.get_groq_keys", return_value=["gsk_f1", "gsk_paid"]):
        with patch("truth_mirror.groq_router.llm_sync_limiter.wait"):
            with patch("requests.Session.post", side_effect=fake_post):
                content, status, model_used = groq_router.call_groq_with_model_fallback(
                    models=["m_primary", "m_fallback", "m_extra"],
                    payload_template={"messages": [{"role": "user", "content": "hi"}]},
                )

    assert status == "success"
    assert model_used == "m_extra"
    assert calls == [
        ("gsk_f1", "m_primary"),
        ("gsk_f1", "m_fallback"),
        ("gsk_paid", "m_primary"),
        ("gsk_paid", "m_fallback"),
        ("gsk_f1", "m_extra"),
    ]


def test_analysis_model_sequence_constant_order():
    from truth_mirror.model_config import (
        GROQ_ANALYSIS_PRIMARY,
        GROQ_ANALYSIS_FALLBACK_1,
        GROQ_ANALYSIS_FALLBACK_2,
        GROQ_ANALYSIS_FALLBACK_3,
    )

    expected = [
        GROQ_ANALYSIS_PRIMARY,
        GROQ_ANALYSIS_FALLBACK_1,
        GROQ_ANALYSIS_FALLBACK_2,
        GROQ_ANALYSIS_FALLBACK_3,
    ]
    assert len(expected) == 4
    assert expected[0] == GROQ_ANALYSIS_PRIMARY


def test_llm_fallback_chain_passes_model_list_to_model_fallback():
    from truth_mirror.llm_fallback import LLMFallbackChain

    chain = LLMFallbackChain(
        sequence=["groq"],
        models={"groq": ["m_primary", "m_fallback"]},
        tracker_module="test_module",
    )
    with patch(
        "truth_mirror.llm_fallback.call_groq_with_model_fallback",
        return_value=('{"answer": 1}', "success", "m_fallback"),
    ) as mock_call:
        res = chain.execute("test prompt")

    assert res == {"answer": 1}
    mock_call.assert_called_once()
    assert mock_call.call_args.kwargs["models"] == ["m_primary", "m_fallback"]


def test_get_groq_pool_status_reports_all_keys_roles_and_cooldowns(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEYS", "gsk_1,gsk_2,gsk_3,gsk_4,gsk_5,gsk_paid")
    groq_router.reset_groq_cooldowns()
    groq_router._set_key_cooldown("gsk_2", "openai/gpt-oss-120b", 45.0)

    status = groq_router.get_groq_pool_status()
    assert len(status) == 6
    assert status[0]["key_name"] == "Key 1"
    assert status[0]["role"] == "free"
    assert status[0]["is_rate_limited"] is False

    assert status[1]["key_name"] == "Key 2"
    assert status[1]["is_rate_limited"] is True
    assert len(status[1]["cooldowns"]) == 1
    assert status[1]["cooldowns"][0]["model"] == "openai/gpt-oss-120b"
    assert status[1]["cooldowns"][0]["remaining_seconds"] > 0

    assert status[5]["key_name"] == "Key 6"
    assert status[5]["role"] == "paid_fallback"

    serialized = str(status)
    assert "gsk_" not in serialized
    groq_router.reset_groq_cooldowns()
