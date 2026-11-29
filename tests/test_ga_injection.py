import pytest
from app import create_app


def test_ga4_tag_injected_when_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("GA_MEASUREMENT_ID", "G-WB96TYQ2F7")
    app = create_app(db_path=str(tmp_path / "test_ga.db"), test_config={"TESTING": True})
    with app.test_client() as client:
        for route in ["/", "/app", "/admin"]:
            res = client.get(route)
            assert res.status_code == 200, f"Route {route} failed with {res.status_code}"
            assert b"G-WB96TYQ2F7" in res.data, f"GA ID missing in {route}"
            assert b"https://www.googletagmanager.com/gtag/js?id=G-WB96TYQ2F7" in res.data, f"GA tag missing in {route}"


def test_ga4_tag_omitted_when_blank(tmp_path, monkeypatch):
    monkeypatch.delenv("GA_MEASUREMENT_ID", raising=False)
    app = create_app(db_path=str(tmp_path / "test_no_ga.db"), test_config={"TESTING": True})
    with app.test_client() as client:
        for route in ["/", "/app", "/admin"]:
            res = client.get(route)
            assert res.status_code == 200, f"Route {route} failed with {res.status_code}"
            assert b"googletagmanager" not in res.data, f"GA tag unexpectedly present in {route}"
