"""Unit tests for the cross-tier grading rules (no database required)."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from domain.spectrum_grading import (  # noqa: E402
    GRADE_A_RIPPLE_PCT,
    MAX_FIT_RMSE_X,
    MAX_NOMINAL_OFFSET_PCT,
    RETEST_RIPPLE_PCT,
    fit_response,
    grade_response,
    rank_entries,
)

POSITIONS = (0, 20, 40, 50, 60, 80, 100)
PITCH_UM = 50.0


def readings(center_x: float, edge_delta_pct: float, *, pitch_um=PITCH_UM, noise=0.0):
    """Quadratic response reaching edge_delta_pct (of nominal) at radius 1."""
    nominal = center_x
    rows = []
    for radius in POSITIONS:
        t = radius / 100.0
        magnification = center_x + nominal * edge_delta_pct / 100.0 * t**2 + noise * np.sin(7 * t)
        rows.append({"radius_hundredths": radius, "image_pitch_um": round(pitch_um * magnification, 3)})
    return rows


def test_relative_ripple_matches_edge_minus_center_over_nominal():
    metrics = fit_response(readings(10.0, 0.8), PITCH_UM, 10.0)
    assert metrics.relative_edge_ripple_pct == pytest.approx(0.8, abs=0.02)
    assert metrics.edge_x > metrics.center_x


def test_same_ripple_across_10x_and_30x_tiers_gets_same_grade():
    ten = fit_response(readings(10.0, 0.4), PITCH_UM, 10.0)
    thirty = fit_response(readings(30.0, 0.4), PITCH_UM, 30.0)
    # Absolute edge change differs threefold, but the relative ripple is equal.
    assert (thirty.edge_x - thirty.center_x) == pytest.approx(
        3 * (ten.edge_x - ten.center_x), rel=0.02
    )
    assert thirty.relative_edge_ripple_pct == pytest.approx(
        ten.relative_edge_ripple_pct, abs=1e-6
    )
    assert grade_response(ten)[0] == grade_response(thirty)[0] == "A"


def test_grade_a_b_and_retest_boundaries():
    a = fit_response(readings(10.0, GRADE_A_RIPPLE_PCT), PITCH_UM, 10.0)
    b = fit_response(readings(10.0, (GRADE_A_RIPPLE_PCT + RETEST_RIPPLE_PCT) / 2), PITCH_UM, 10.0)
    hold = fit_response(readings(10.0, RETEST_RIPPLE_PCT + 0.2), PITCH_UM, 10.0)
    assert grade_response(a)[0] == "A"
    assert grade_response(b)[0] == "B"
    assert grade_response(hold)[0] == "retest"
    assert "edge_ripple_retest" not in grade_response(hold)[1]


def test_nominal_mismatch_stays_visible_but_keeps_ripple_grade():
    # 30x marked lens whose centre actually measures ~31x (>2% off): calibration
    # pending, yet its small ripple still places it in grade A on the spectrum.
    metrics = fit_response(readings(31.0, 0.3, ), PITCH_UM, 30.0)
    assert metrics.nominal_offset_pct > MAX_NOMINAL_OFFSET_PCT
    grade, flags = grade_response(metrics)
    assert grade == "A"
    assert "nominal_magnification_mismatch" in flags


def test_unstable_fit_forces_retest_even_with_small_ripple():
    rows = readings(10.0, 0.1, noise=0.25)
    metrics = fit_response(rows, PITCH_UM, 10.0)
    assert metrics.fit_rmse_x > MAX_FIT_RMSE_X
    grade, flags = grade_response(metrics)
    assert grade == "retest"
    assert "unstable_response_fit" in flags


def test_negative_ripple_uses_magnitude():
    metrics = fit_response(readings(10.0, -0.9), PITCH_UM, 10.0)
    assert metrics.relative_edge_ripple_pct < 0
    grade, _ = grade_response(metrics)
    assert grade == "B"


def test_rank_orders_by_grade_then_ripple_and_is_dense():
    entries = [
        {"eyepiece": "L3", "grade": "B", "relative_edge_ripple_pct": 0.7,
         "nominal_offset_pct": 0.1},
        {"eyepiece": "L1", "grade": "A", "relative_edge_ripple_pct": 0.2,
         "nominal_offset_pct": 0.1},
        {"eyepiece": "L4", "grade": "retest", "relative_edge_ripple_pct": 1.5,
         "nominal_offset_pct": 0.1},
        {"eyepiece": "L2", "grade": "A", "relative_edge_ripple_pct": 0.4,
         "nominal_offset_pct": 0.1},
    ]
    ranked = rank_entries([dict(item) for item in entries])
    assert [item["eyepiece"] for item in ranked] == ["L1", "L2", "L3", "L4"]
    assert [item["rank_no"] for item in ranked] == [1, 2, 3, 4]


def test_48_eyepieces_grade_inside_two_seconds():
    import time

    rng = np.random.default_rng(20261208)
    start = time.perf_counter()
    graded = []
    for index in range(48):
        nominal = 10.0 if index % 2 == 0 else 30.0
        ripple = float(rng.uniform(-1.2, 1.2))
        center = nominal * float(rng.uniform(0.975, 1.025))
        metrics = fit_response(readings(center, ripple), PITCH_UM, nominal)
        grade, flags = grade_response(metrics)
        graded.append({
            "eyepiece": f"E{index:02d}", "grade": grade,
            "relative_edge_ripple_pct": metrics.relative_edge_ripple_pct,
            "nominal_offset_pct": metrics.nominal_offset_pct,
        })
    rank_entries(graded)
    elapsed = time.perf_counter() - start
    assert elapsed < 2.0
    assert len({item["rank_no"] for item in graded}) == 48


def test_cross_tier_pair_with_equal_ripple_ends_up_adjacent_and_same_grade():
    entries = []
    for index, (nominal, ripple) in enumerate(((10.0, 0.35), (30.0, 0.35), (10.0, 0.9))):
        metrics = fit_response(readings(nominal, ripple), PITCH_UM, nominal)
        grade, _ = grade_response(metrics)
        entries.append({
            "eyepiece": f"T{index}", "grade": grade,
            "relative_edge_ripple_pct": metrics.relative_edge_ripple_pct,
            "nominal_offset_pct": metrics.nominal_offset_pct,
        })
    ranked = rank_entries(entries)
    assert ranked[0]["grade"] == ranked[1]["grade"] == "A"
    assert ranked[2]["grade"] == "B"
