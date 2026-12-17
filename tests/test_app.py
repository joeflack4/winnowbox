from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>x</title>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    return tmp_path


def test_health_needs_no_session(web_dist: Path) -> None:
    r = TestClient(create_app(web_dist=web_dist)).get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_security_headers_on_every_response(web_dist: Path) -> None:
    c = TestClient(create_app(web_dist=web_dist))
    for path in ("/api/health", "/", "/robots.txt", "/api/missing"):
        h = c.get(path).headers
        assert "script-src 'self'" in h["content-security-policy"]
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "same-origin"


def test_static_and_spa_fallback(web_dist: Path) -> None:
    c = TestClient(create_app(web_dist=web_dist))
    assert c.get("/").text.startswith("<!doctype html>")
    assert c.get("/settings/labels").text.startswith("<!doctype html>")
    assert c.get("/assets/app.js").text == "console.log(1)"
    assert "immutable" in c.get("/assets/app.js").headers["cache-control"]
    assert c.get("/../../etc/passwd").text.startswith("<!doctype html>")
    assert "Disallow: /" in c.get("/robots.txt").text


def test_unknown_api_route_is_json_404(web_dist: Path) -> None:
    r = TestClient(create_app(web_dist=web_dist)).get("/api/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_missing_build_answers_503(tmp_path: Path) -> None:
    assert TestClient(create_app(web_dist=tmp_path / "none")).get("/").status_code == 503


def test_test_hooks_refused_with_real_gmail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_HOOKS", "1")
    monkeypatch.setenv("GMAIL_MODE", "real")
    with pytest.raises(RuntimeError):
        create_app()
