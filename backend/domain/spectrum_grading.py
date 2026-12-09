"""Cross-tier eyepiece grading rules.

The spectrum must place 10x and 30x eyepieces on one scale, so every decision
uses *dimensionless relative* quantities (percent of nominal magnification)
instead of the absolute magnification differences used for pair recognition.

The relative edge ripple is the fitted magnification change from field centre
to the full-radius edge, expressed as a percentage of the nominal power.  A
10x and a 30x lens with identical response curvature therefore show identical
ripple and must land in the same grade.
"""
from dataclasses import dataclass

import numpy as np
from numpy.polynomial import Chebyshev

# Relative edge ripple is allowed up to 1.0% before the lens is sent back for
# another measurement; within that band 0.5% separates grade A from B.
GRADE_A_RIPPLE_PCT = 0.5
RETEST_RIPPLE_PCT = 1.0
# An unstable Chebyshev fit (> 0.08x residual, matching the pair rule) means the
# measured edge response itself cannot be trusted and forces a re-measurement.
MAX_FIT_RMSE_X = 0.08
# A centre magnification more than 2% off the marked power is a calibration
# problem, not a ripple problem: the lens stays in its ripple grade but is
# flagged for calibration and never hidden from the spectrum.
MAX_NOMINAL_OFFSET_PCT = 2.0

EDGE_RADIUS = 1.0
CENTER_RADIUS = 0.0


@dataclass(frozen=True)
class FittedResponse:
    center_x: float
    edge_x: float
    relative_edge_ripple_pct: float
    nominal_offset_pct: float
    fit_rmse_x: float
    coefficients: list[float]


def fit_response(readings, pitch_um: float, nominal_x: float) -> FittedResponse:
    """Fit the degree-2 Chebyshev curve and derive relative spectrum metrics."""
    rows = sorted(readings, key=lambda point: point["radius_hundredths"])
    radii = np.array([point["radius_hundredths"] for point in rows], dtype=float) / 100.0
    ratios = (
        np.array([float(point["image_pitch_um"]) for point in rows], dtype=float)
        / float(pitch_um)
    )
    estimated = Chebyshev.fit(radii, ratios, deg=2, domain=[0.0, 1.0])
    rmse = float(np.sqrt(np.mean((estimated(radii) - ratios) ** 2)))
    center_x, edge_x = (float(estimated(at)) for at in (CENTER_RADIUS, EDGE_RADIUS))
    nominal = float(nominal_x)
    ripple = (edge_x - center_x) * 100.0 / nominal
    offset = max(abs(center_x - nominal), abs(edge_x - nominal)) * 100.0 / nominal
    return FittedResponse(
        center_x=round(center_x, 6),
        edge_x=round(edge_x, 6),
        relative_edge_ripple_pct=round(ripple, 6),
        nominal_offset_pct=round(offset, 6),
        fit_rmse_x=round(rmse, 6),
        coefficients=estimated.coef.round(7).tolist(),
    )


def grade_response(metrics: FittedResponse) -> tuple[str, list[str]]:
    """Return (grade, flags). Same ripple across tiers gives the same grade."""
    flags: list[str] = []
    ripple = abs(metrics.relative_edge_ripple_pct)
    if metrics.fit_rmse_x > MAX_FIT_RMSE_X:
        flags.append("unstable_response_fit")
    if metrics.nominal_offset_pct > MAX_NOMINAL_OFFSET_PCT:
        flags.append("nominal_magnification_mismatch")
    # The real edge response still failing its tolerance forces a re-measure,
    # regardless of how stable or well-calibrated the centre reading looks.
    if ripple > RETEST_RIPPLE_PCT or "unstable_response_fit" in flags:
        grade = "retest"
    elif ripple <= GRADE_A_RIPPLE_PCT:
        grade = "A"
    else:
        grade = "B"
    return grade, flags


def calibration_state(flags: list[str]) -> str:
    return "calibration_pending" if "nominal_magnification_mismatch" in flags else "calibrated"


def rank_entries(entries: list[dict]) -> list[dict]:
    """Order by ripple quality and assign stable, tie-breaking rank numbers."""
    grade_weight = {"A": 0, "B": 1, "retest": 2}
    ordered = sorted(
        entries,
        key=lambda item: (
            grade_weight[item["grade"]],
            abs(item["relative_edge_ripple_pct"]),
            item["nominal_offset_pct"],
            item["eyepiece"],
        ),
    )
    for position, item in enumerate(ordered, start=1):
        item["rank_no"] = position
    return ordered
