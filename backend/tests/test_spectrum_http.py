"""End-to-end HTTP tests with the persistence layer stubbed out.

Skipped automatically when httpx (starlette TestClient dependency) is absent;
the route functions themselves are covered by test_spectrum_routes.py.
"""
from contextlib import contextmanager

import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from core.access import identity  # noqa: E402
from domain import eyepiece_spectrum, spectrum_routes  # noqa: E402


class StubConn:
    pass


@contextmanager
def fake_transaction():
    yield StubConn()


def _client(monkeypatch):
    # Bypass bearer authentication with a fixed operator identity.
    main.app.dependency_overrides[identity] = (
        lambda: {"id": 1, "username": "operator", "role": "operator"}
    )
    # The route module imported the name directly, so patch it there.
    monkeypatch.setattr(spectrum_routes, "transaction", fake_transaction)
    return TestClient(main.app)


def test_build_endpoint_publishes_batch_with_sla_header(monkeypatch):
    def fake_build(conn, actor):
        assert actor == "operator"
        return {
            "batch_id": 11, "reused": False, "eyepiece_count": 48,
            "entries": [{"eyepiece": f"EP-{i:02d}", "rank_no": i + 1} for i in range(48)],
        }

    monkeypatch.setattr(eyepiece_spectrum, "build_spectrum", fake_build)
    with _client(monkeypatch) as client:
        response = client.post("/eyepiece-spectrum/build")

    assert response.status_code == 201
    body = response.json()
    assert body["eyepiece_count"] == 48 and body["batch_id"] == 11
    assert body["within_two_second_target"] is True
    assert "X-Build-Duration-Ms" in response.headers


def test_idempotent_rerun_is_reported_as_reused(monkeypatch):
    monkeypatch.setattr(
        eyepiece_spectrum, "build_spectrum",
        lambda conn, actor: {"batch_id": 11, "reused": True, "eyepiece_count": 48},
    )
    with _client(monkeypatch) as client:
        response = client.post("/eyepiece-spectrum/build")
    assert response.status_code == 201
    assert response.json()["reused"] is True


def test_latest_returns_404_when_no_spectrum_exists(monkeypatch):
    monkeypatch.setattr(eyepiece_spectrum, "latest_batch", lambda conn: None)
    with _client(monkeypatch) as client:
        response = client.get("/eyepiece-spectrum/latest")
    assert response.status_code == 404


def test_latest_and_batch_detail_read_back_ranks(monkeypatch):
    batch = {
        "id": 11, "eyepiece_count": 2, "status": "published",
        "entries": [
            {"eyepiece": "HS-X30", "rank_no": 1, "grade": "A",
             "calibration_state": "calibrated", "relative_edge_ripple_pct": 0.4},
            {"eyepiece": "HS-EDGE", "rank_no": 2, "grade": "retest",
             "calibration_state": "calibrated", "relative_edge_ripple_pct": 1.2},
        ],
    }
    monkeypatch.setattr(eyepiece_spectrum, "latest_batch", lambda conn: batch)
    monkeypatch.setattr(eyepiece_spectrum, "get_batch", lambda conn, batch_id: batch)
    with _client(monkeypatch) as client:
        latest = client.get("/eyepiece-spectrum/latest")
        detail = client.get("/eyepiece-spectrum/11")

    assert latest.status_code == detail.status_code == 200
    assert [e["rank_no"] for e in latest.json()["entries"]] == [1, 2]
    assert detail.json()["entries"][1]["grade"] == "retest"


def test_build_requires_authentication(monkeypatch):
    with TestClient(main.app) as client:
        response = client.post("/eyepiece-spectrum/build")
    assert response.status_code == 401
    assert response.json()["detail"] == "Bearer token required"
