import pytest
from app import create_app
import app as app_module

@pytest.fixture
def client(tmp_path):
    db_file = str(tmp_path / "test_ui.db")
    flask_app = create_app(db_path=db_file, test_config={"TESTING": True})
    with flask_app.test_client() as client:
        yield client

def test_admin_page_serves_html(client):
    res = client.get("/admin")
    assert res.status_code == 200
    assert "text/html" in res.content_type
    
    html = res.data.decode("utf-8")
    assert "Truth Mirror Telemetry" in html
    assert "Key Diagnostics" in html
    assert "Overview Telemetry" in html
    assert "tm_admin_token" in html
    assert "/api/admin/login" in html
    assert "/api/admin/metrics" in html
    assert "/api/admin/keys" in html
    assert "/api/admin/overall" in html
    assert "tabBtnOverview" in html
    assert "tabBtnOverall" in html
    assert "tabBtnUsers" in html
    assert "tabBtnKeys" in html
    assert "dailyClaimsChart" in html
    assert "usersTableBody" in html
    assert "userSearchInput" in html
    assert "kpiClaimsToday" in html
    assert "kpiPoolHealth" in html
    assert "recentEventsTableBody" in html
    assert "keyErrorsTableBody" in html
    assert "authModal" in html
    assert "3 Failed Attempts = 6hr Lockout" in html

def test_admin_page_missing_file(client, monkeypatch, tmp_path):
    non_existent = tmp_path / "missing_admin.html"
    monkeypatch.setattr(app_module, "ADMIN_FILE", non_existent)
    res = client.get("/admin")
    assert res.status_code == 404
    assert b"Admin Dashboard File Missing" in res.data
