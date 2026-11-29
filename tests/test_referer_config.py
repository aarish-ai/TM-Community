import os
from truth_mirror.utils import get_openrouter_referer

def test_openrouter_referer_is_configurable(monkeypatch):
    monkeypatch.setenv("APP_REFERER", "https://custom-domain.net")
    assert get_openrouter_referer() == "https://custom-domain.net"

def test_openrouter_referer_defaults_to_truth_mirror(monkeypatch):
    monkeypatch.delenv("APP_REFERER", raising=False)
    assert get_openrouter_referer() == "https://truth-mirror.net"
