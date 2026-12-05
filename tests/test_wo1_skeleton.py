"""WO-1 unit tests for FastAPI skeleton, mobile page, and passcode guard."""
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_healthz_returns_ok():
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_health_returns_ok():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_index_returns_mobile_cook_oredi_page():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text
    assert "Cook Oredi?" in body
    assert 'name="viewport"' in body
    assert "Order lah" in body
    assert "Hold to talk" in body


def test_passcode_required_on_protected_endpoint(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "kopi-o-kosong")

    r_missing = client.post("/api/passcode-check")
    assert r_missing.status_code == 401
    assert "Who you? Need passcode." in r_missing.json()["detail"]

    r_wrong = client.post("/api/passcode-check", headers={"X-Passcode": "teh-tarik"})
    assert r_wrong.status_code == 401

    r_ok = client.post("/api/passcode-check", headers={"X-Passcode": "kopi-o-kosong"})
    assert r_ok.status_code == 200
    assert r_ok.json() == {"ok": True}
