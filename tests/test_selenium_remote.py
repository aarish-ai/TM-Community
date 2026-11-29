import os
import pytest
from unittest.mock import patch, MagicMock


def test_selenium_remote_when_env_set():
    """_get_selenium_driver must use Remote WebDriver when SELENIUM_REMOTE_URL is set."""
    from truth_mirror.retrieval_news import _get_selenium_driver

    remote_endpoint = "http://selenium:4444/wd/hub"
    with patch.dict(os.environ, {"SELENIUM_REMOTE_URL": remote_endpoint}):
        with patch("selenium.webdriver.Remote") as mock_remote, \
             patch("selenium.webdriver.Chrome") as mock_chrome:
            mock_driver = MagicMock()
            mock_remote.return_value = mock_driver

            driver = _get_selenium_driver()

            assert mock_remote.called, "webdriver.Remote should be called when SELENIUM_REMOTE_URL is set"
            assert not mock_chrome.called, "webdriver.Chrome should not be called when SELENIUM_REMOTE_URL is set"

            # Check command_executor passed to Remote
            _, kwargs = mock_remote.call_args
            assert kwargs.get("command_executor") == remote_endpoint or mock_remote.call_args[0][0] == remote_endpoint

            # Verify options passed
            options = kwargs.get("options") or (mock_remote.call_args[0][1] if len(mock_remote.call_args[0]) > 1 else None)
            assert options is not None

            # Verify insecure flags are removed
            arguments = getattr(options, "arguments", [])
            assert "--ignore-certificate-errors" not in arguments
            assert "--ignore-ssl-errors" not in arguments


def test_selenium_insecure_flags_removed_local():
    """_get_selenium_driver must not include insecure SSL flags even in local fallback mode."""
    from truth_mirror.retrieval_news import _get_selenium_driver

    with patch.dict(os.environ, {}, clear=True):
        if "SELENIUM_REMOTE_URL" in os.environ:
            del os.environ["SELENIUM_REMOTE_URL"]

        with patch("selenium.webdriver.Chrome") as mock_chrome, \
             patch("webdriver_manager.chrome.ChromeDriverManager") as mock_mgr, \
             patch("selenium.webdriver.chrome.service.Service") as mock_svc:
            mock_driver = MagicMock()
            mock_chrome.return_value = mock_driver

            driver = _get_selenium_driver()

            assert mock_chrome.called
            _, kwargs = mock_chrome.call_args
            options = kwargs.get("options") or (mock_chrome.call_args[0][1] if len(mock_chrome.call_args[0]) > 1 else None)
            arguments = getattr(options, "arguments", [])
            assert "--ignore-certificate-errors" not in arguments
            assert "--ignore-ssl-errors" not in arguments


def test_docker_compose_selenium_sidecar():
    """docker-compose.yml must define selenium standalone-chrome service and wire SELENIUM_REMOTE_URL."""
    import yaml
    from pathlib import Path

    compose_file = Path("docker-compose.yml")
    assert compose_file.exists()

    content = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
    services = content.get("services", {})

    assert "selenium" in services, "selenium service must be defined in docker-compose.yml"
    selenium_svc = services["selenium"]
    assert selenium_svc.get("image") == "selenium/standalone-chrome:4.18.0"
    assert selenium_svc.get("shm_size") == "2gb"

    web_svc = services.get("truth-mirror") or services.get("web")
    assert web_svc is not None, "Web application service not found in docker-compose.yml"

    assert "selenium" in web_svc.get("depends_on", [])

    env = web_svc.get("environment", [])
    if isinstance(env, list):
        has_remote = any(
            item.startswith("SELENIUM_REMOTE_URL=") or item.startswith("SELENIUM_REMOTE_URL:")
            for item in env
        )
    elif isinstance(env, dict):
        has_remote = "SELENIUM_REMOTE_URL" in env
    else:
        has_remote = False
    assert has_remote, "SELENIUM_REMOTE_URL must be defined in web service environment"
