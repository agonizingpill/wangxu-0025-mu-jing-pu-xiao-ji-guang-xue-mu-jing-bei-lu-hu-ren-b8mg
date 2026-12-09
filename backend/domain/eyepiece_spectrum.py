"""Build the immutable, cross-magnification eyepiece spectrum.

A build reads the latest scan registered for every eyepiece, grades each lens
on relative (dimensionless) edge ripple and publishes one immutable batch.
The whole build runs inside a single transaction: any failure rolls back, so
the previously published spectrum, signed certificates and sealed kits stay
exactly as they were. Re-running with unchanged inputs returns the existing
batch instead of creating a new spectrum version.
"""
import hashlib
import json

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain.spectrum_grading import (
    calibration_state,
    fit_response,
    grade_response,
    rank_entries,
)


def latest_scans(conn):
    """One row per eyepiece: its most recently registered scan with readings.

    ROW_NUMBER deterministically resolves same-day re-scans (newest export code
    wins) so every eyepiece contributes exactly one spectrum entry.
    """
    return conn.execute(
        """
        WITH ranked AS (
            SELECT s.code AS scan, s.eyepiece, e.nominal_x, g.pitch_um,
                   s.measured_on,
                   ROW_NUMBER() OVER (
                       PARTITION BY s.eyepiece
                       ORDER BY s.measured_on DESC, s.code DESC
                   ) AS rn
            FROM grid_scans s
            JOIN eyepieces e ON e.code = s.eyepiece
            JOIN grid_standards g ON g.code = s.slide
        )
        SELECT r.scan, r.eyepiece, r.nominal_x, r.pitch_um, r.measured_on,
               json_agg(
                   json_build_object(
                       'radius_hundredths', p.radius_hundredths,
                       'image_pitch_um', p.image_pitch_um
                   ) ORDER BY p.radius_hundredths
               ) AS readings
        FROM ranked r
        JOIN grid_readings p ON p.scan = r.scan
        WHERE r.rn = 1
        GROUP BY r.scan, r.eyepiece, r.nominal_x, r.pitch_um, r.measured_on
        ORDER BY r.eyepiece
        """
    ).fetchall()


def input_fingerprint(rows) -> str:
    """Stable hash of every graded input; identical inputs reuse one version."""
    payload = [
        {
            "eyepiece": row["eyepiece"],
            "scan": row["scan"],
            "nominal_x": float(row["nominal_x"]),
            "pitch_um": float(row["pitch_um"]),
            "readings": [
                [point["radius_hundredths"], float(point["image_pitch_um"])]
                for point in row["readings"]
            ],
        }
        for row in rows
    ]
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def compute_entries(rows) -> list[dict]:
    """Grade and rank every latest-scan row; pure function of the input data."""
    entries = []
    for row in rows:
        metrics = fit_response(row["readings"], row["pitch_um"], row["nominal_x"])
        grade, flags = grade_response(metrics)
        entries.append({
            "eyepiece": row["eyepiece"],
            "scan": row["scan"],
            "nominal_x": float(row["nominal_x"]),
            "grade": grade,
            "calibration_state": calibration_state(flags),
            "center_x": metrics.center_x,
            "edge_x": metrics.edge_x,
            "relative_edge_ripple_pct": metrics.relative_edge_ripple_pct,
            "nominal_offset_pct": metrics.nominal_offset_pct,
            "fit_rmse_x": metrics.fit_rmse_x,
            "flags": flags,
        })
    return rank_entries(entries)


def build_spectrum(conn, actor: str) -> dict:
    # Serialise builds so two concurrent morning runs over identical inputs can
    # never both pass the fingerprint check and publish duplicate versions.
    conn.execute("SELECT pg_advisory_xact_lock(884302)")
    rows = latest_scans(conn)
    if not rows:
        raise DomainError(409, "No registered grid scans are available to build a spectrum")
    fingerprint = input_fingerprint(rows)

    existing = conn.execute(
        "SELECT id FROM eyepiece_spectrum_batches WHERE input_sha256=%s",
        (fingerprint,),
    ).fetchone()
    if existing is not None:
        # Same inputs: hand back the existing version without creating a new one.
        previous = get_batch(conn, existing["id"])
        return {
            "batch_id": previous["id"], "reused": True,
            "eyepiece_count": len(previous["entries"]),
            "built_at": previous["built_at"], "entries": previous["entries"],
        }

    entries = compute_entries(rows)

    batch = conn.execute(
        """
        INSERT INTO eyepiece_spectrum_batches(input_sha256,eyepiece_count,built_by)
        VALUES (%s,%s,%s) RETURNING id, built_at
        """, (fingerprint, len(entries), actor),
    ).fetchone()
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO eyepiece_spectrum_entries(
                batch_id,eyepiece,scan,nominal_x,rank_no,grade,calibration_state,
                center_x,edge_x,relative_edge_ripple_pct,nominal_offset_pct,
                fit_rmse_x,flags)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            [
                (
                    batch["id"], item["eyepiece"], item["scan"], item["nominal_x"],
                    item["rank_no"], item["grade"], item["calibration_state"],
                    item["center_x"], item["edge_x"], item["relative_edge_ripple_pct"],
                    item["nominal_offset_pct"], item["fit_rmse_x"],
                    Jsonb(item["flags"]),
                )
                for item in entries
            ],
        )
    for item in entries:
        item["batch_id"] = batch["id"]
    return {
        "batch_id": batch["id"], "reused": False, "eyepiece_count": len(entries),
        "built_at": batch["built_at"], "entries": entries,
    }


def latest_batch(conn) -> dict | None:
    batch = conn.execute(
        "SELECT * FROM eyepiece_spectrum_batches ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if batch is None:
        return None
    entries = conn.execute(
        "SELECT * FROM eyepiece_spectrum_entries WHERE batch_id=%s ORDER BY rank_no",
        (batch["id"],),
    ).fetchall()
    return {**batch, "entries": entries}


def get_batch(conn, batch_id: int) -> dict:
    batch = conn.execute(
        "SELECT * FROM eyepiece_spectrum_batches WHERE id=%s", (batch_id,)
    ).fetchone()
    if batch is None:
        raise DomainError(404, "Spectrum batch not found")
    entries = conn.execute(
        "SELECT * FROM eyepiece_spectrum_entries WHERE batch_id=%s ORDER BY rank_no",
        (batch_id,),
    ).fetchall()
    return {**batch, "entries": entries}
