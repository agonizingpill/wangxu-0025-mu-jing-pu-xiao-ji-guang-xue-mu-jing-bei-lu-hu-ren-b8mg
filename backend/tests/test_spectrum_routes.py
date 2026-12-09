"""Route-layer tests using stubbed persistence (no database, no HTTP server)."""
from contextlib import contextmanager

import pytest

from core.errors import DomainError
from domain import spectrum_routes


class _ResponseStub:
    def __init__(self):
        self.headers = {}
        self.status_code = None


@contextmanager
def fake_transaction(stub):
    yield stub


def test_build_reports_duration_and_two_second_target(monkeypatch):
    class StubConn:
        pass

    captured = {}

    def fake_build(conn, actor):
        captured["actor"] = actor
        return {"batch_id": 7, "reused": False, "eyepiece_count": 48}

    monkeypatch.setattr(spectrum_routes.eyepiece_spectrum, "build_spectrum", fake_build)
    monkeypatch.setattr(spectrum_routes, "transaction", lambda: fake_transaction(StubConn()))

    response = _ResponseStub()
    result = spectrum_routes.build(response, actor={"username": "operator"})

    assert captured["actor"] == "operator"
    assert result["batch_id"] == 7
    assert result["within_two_second_target"] is True
    assert float(response.headers["X-Build-Duration-Ms"]) >= 0


def test_latest_raises_404_when_no_batch_exists(monkeypatch):
    class StubConn:
        pass

    monkeypatch.setattr(
        spectrum_routes.eyepiece_spectrum, "latest_batch", lambda conn: None
    )
    monkeypatch.setattr(spectrum_routes, "transaction", lambda: fake_transaction(StubConn()))

    with pytest.raises(DomainError) as exc:
        spectrum_routes.latest(_actor={"username": "viewer"})
    assert exc.value.status == 404


def test_detail_returns_batch_payload(monkeypatch):
    class StubConn:
        pass

    payload = {"id": 3, "entries": [{"rank_no": 1, "eyepiece": "EP-00"}]}
    monkeypatch.setattr(
        spectrum_routes.eyepiece_spectrum, "get_batch", lambda conn, batch_id: payload
    )
    monkeypatch.setattr(spectrum_routes, "transaction", lambda: fake_transaction(StubConn()))

    assert spectrum_routes.detail(3, _actor={"username": "viewer"}) is payload
