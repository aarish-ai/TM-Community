import os
import re
from pathlib import Path
import pytest
from app import create_app, run_server


def test_dockerfile_security_and_workers():
    dockerfile_path = Path("Dockerfile")
    assert dockerfile_path.exists(), "Dockerfile must exist"
    content = dockerfile_path.read_text(encoding="utf-8")

    # Assert non-root user
    assert re.search(r"USER\s+appuser", content), "Dockerfile must specify non-root USER appuser"

    # Assert HEALTHCHECK directive exists
    assert "HEALTHCHECK" in content, "Dockerfile must define a HEALTHCHECK"
    assert "curl -f http://localhost:8080/ || exit 1" in content, "HEALTHCHECK must check http://localhost:8080/"

    # Assert CMD uses Gunicorn with at least 2 workers, threads, and max-requests
    assert "gunicorn" in content, "Dockerfile CMD must run gunicorn"
    assert re.search(r'("-w"|"--workers")\s*,\s*"[2-9]\d*"', content) or "-w 2" in content or "--workers 2" in content, "Gunicorn must run with at least 2 workers"
    assert "--threads" in content, "Gunicorn must configure threads"
    assert "--max-requests" in content, "Gunicorn must configure max-requests"


def test_app_debug_mode_default_false(monkeypatch):
    # Ensure default execution has debug=False
    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    app = create_app(test_config={"TESTING": False})
    assert app.config.get("DEBUG") is False or app.debug is False

    # Check run_server logic in app.py source or signature
    app_py_content = Path("app.py").read_text(encoding="utf-8")
    assert 'os.environ.get("FLASK_DEBUG", "0")' in app_py_content or 'os.environ.get("FLASK_DEBUG")' in app_py_content
    assert "debug=True" not in app_py_content.replace('debug=True if', ''), "Debug mode should not be hardcoded to True"
