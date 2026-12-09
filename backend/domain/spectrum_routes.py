"""Publish and read the cross-magnification eyepiece spectrum."""
import time

from fastapi import APIRouter, Depends, Response

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import eyepiece_spectrum

router = APIRouter(tags=["跨档目镜谱"])

# The morning mixed-tier run must get a full spectrum for ~48 eyepieces back
# inside two seconds, including the response curve fits. The deadline is
# enforced by the performance test suite and surfaced via X-Build-Duration-Ms;
# a completed build is never discarded, so failure can never leave a caller
# looking at a half-written spectrum.
BUILD_DEADLINE_SECONDS = 2.0


@router.post("/eyepiece-spectrum/build", status_code=201)
def build(response: Response, actor=Depends(allow("operator", "admin"))):
    started = time.perf_counter()
    with transaction() as conn:
        result = eyepiece_spectrum.build_spectrum(conn, actor["username"])
    elapsed = time.perf_counter() - started
    response.headers["X-Build-Duration-Ms"] = str(round(elapsed * 1000, 3))
    result["build_duration_ms"] = round(elapsed * 1000, 3)
    result["within_two_second_target"] = elapsed <= BUILD_DEADLINE_SECONDS
    return result


@router.get("/eyepiece-spectrum/latest")
def latest(_actor=Depends(allow())):
    with transaction() as conn:
        batch = eyepiece_spectrum.latest_batch(conn)
    if batch is None:
        raise DomainError(404, "No eyepiece spectrum has been built yet")
    return batch


@router.get("/eyepiece-spectrum/{batch_id}")
def detail(batch_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        return eyepiece_spectrum.get_batch(conn, batch_id)
