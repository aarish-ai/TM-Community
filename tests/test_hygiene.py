import os
from pathlib import Path
import pytest
from truth_mirror.testing_logger import TestingLogger
from truth_mirror.models import GeopoliticalResult


def test_gitignore_clean_and_contains_required_entries():
    gitignore_path = Path(".gitignore")
    assert gitignore_path.exists(), ".gitignore must exist"
    
    raw_bytes = gitignore_path.read_bytes()
    assert b"\x00" not in raw_bytes, ".gitignore contains null bytes (corrupted encoding)"
    
    content = raw_bytes.decode("utf-8")
    lines = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
    
    required = [
        "truth_mirror.db",
        "all_code.txt",
        "scan_results.txt",
        "error_run.txt",
    ]
    for req in required:
        assert any(req == l or req in l for l in lines), f"Missing {req} in .gitignore"


def test_testing_logger_gated_by_debug_logging(monkeypatch, tmp_path):
    mock_result = GeopoliticalResult(
        claim="Test claim",
        is_geopolitical=False,
        rejection_reason="Out of scope",
    )

    # 1. Unset DEBUG_LOGGING -> disabled
    monkeypatch.delenv("DEBUG_LOGGING", raising=False)
    logger_unset = TestingLogger()
    assert hasattr(logger_unset, "enabled"), "TestingLogger must have an 'enabled' attribute"
    assert logger_unset.enabled is False
    logger_unset.log_file = str(tmp_path / "unset_test.md")
    logger_unset.count_file = str(tmp_path / "unset_count.txt")
    logger_unset.log_run("Test claim", mock_result, [], 1.5)
    assert not os.path.exists(logger_unset.log_file)
    assert not os.path.exists(logger_unset.count_file)

    # 2. DEBUG_LOGGING="0" -> disabled
    monkeypatch.setenv("DEBUG_LOGGING", "0")
    logger_zero = TestingLogger()
    assert logger_zero.enabled is False

    # 3. DEBUG_LOGGING="false" -> disabled
    monkeypatch.setenv("DEBUG_LOGGING", "false")
    logger_false = TestingLogger()
    assert logger_false.enabled is False

    # 4. DEBUG_LOGGING="1" -> enabled and writes
    monkeypatch.setenv("DEBUG_LOGGING", "1")
    logger_one = TestingLogger()
    assert logger_one.enabled is True
    logger_one.log_file = str(tmp_path / "enabled_test.md")
    logger_one.count_file = str(tmp_path / "enabled_count.txt")
    logger_one.log_run("Test claim", mock_result, [], 1.5)
    assert os.path.exists(logger_one.log_file)
    assert os.path.exists(logger_one.count_file)
    with open(logger_one.count_file, "r") as f:
        assert f.read().strip() == "2"  # started at 1, incremented to 2


def test_requirements_pinned_with_double_equals():
    req_path = Path("requirements.txt")
    assert req_path.exists(), "requirements.txt must exist"
    
    content = req_path.read_text(encoding="utf-8")
    lines = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
    assert len(lines) > 0
    
    unpinned = []
    for line in lines:
        if "==" not in line or ">=" in line or "<=" in line or "~=" in line:
            unpinned.append(line)
            
    assert len(unpinned) == 0, f"Found unpinned requirements: {unpinned}"
