"""Pure build-pipeline tests plus a PostgreSQL-gated integration suite."""
import os

import pytest

from domain import eyepiece_spectrum as spectrum
from domain.spectrum_grading import RETEST_RIPPLE_PCT

POSITIONS = (0, 20, 40, 50, 60, 80, 100)
PITCH_UM = 50.0


def scan_row(eyepiece, nominal_x, center_x, edge_delta_pct, *, noise=0.0):
    import numpy as np

    rows = []
    for radius in POSITIONS:
        t = radius / 100.0
        magnification = (
            center_x + nominal_x * edge_delta_pct / 100.0 * t**2 + noise * np.sin(7 * t)
        )
        rows.append({
            "radius_hundredths": radius,
            "image_pitch_um": round(PITCH_UM * magnification, 3),
        })
    return {
        "eyepiece": eyepiece, "scan": eyepiece + "-SCAN", "nominal_x": nominal_x,
        "pitch_um": PITCH_UM, "measured_on": "2026-12-08", "readings": rows,
    }


def test_compute_entries_grades_ranks_and_flags():
    rows = [
        scan_row("QH-E10", 10.0, 10.01, 0.3),                       # A, calibrated
        scan_row("QH-X30", 30.0, 30.02, 0.3),                       # A cross-tier, same ripple
        scan_row("HS-DRIFT", 10.0, 10.39, 0.3),                     # A ripple, calibration pending
        scan_row("HS-EDGE", 10.0, 10.0, RETEST_RIPPLE_PCT + 0.3),   # real edge ripple -> retest
    ]
    entries = spectrum.compute_entries([dict(r) for r in rows])
    assert len(entries) == 4
    assert [e["rank_no"] for e in entries] == [1, 2, 3, 4]

    by_code = {e["eyepiece"]: e for e in entries}
    ten, thirty = by_code["QH-E10"], by_code["QH-X30"]
    # Equal relative ripple across tiers must produce the same grade.
    assert ten["grade"] == thirty["grade"] == "A"
    assert abs(ten["relative_edge_ripple_pct"] - thirty["relative_edge_ripple_pct"]) < 1e-6

    drift = by_code["HS-DRIFT"]
    assert drift["calibration_state"] == "calibration_pending"
    assert "nominal_magnification_mismatch" in drift["flags"]
    # A nominal mismatch must not push the lens out of its ripple grade or hide it.
    assert drift["grade"] == "A" and drift["rank_no"] in (1, 2, 3, 4)

    edge = by_code["HS-EDGE"]
    assert edge["grade"] == "retest"
    assert edge["calibration_state"] == "calibrated"


def test_input_fingerprint_is_stable_and_input_sensitive():
    rows = [scan_row("E1", 10.0, 10.0, 0.4), scan_row("E2", 30.0, 30.0, 0.4)]
    first = spectrum.input_fingerprint(rows)
    second = spectrum.input_fingerprint([dict(r) for r in rows])
    assert first == second

    changed = [dict(r) for r in rows]
    changed[1]["readings"][-1]["image_pitch_um"] += 0.01
    assert spectrum.input_fingerprint(changed) != first


@pytest.fixture(scope="module")
def conn():
    if os.environ.get("TEST_DATABASE_URL") is None:
        pytest.skip("set TEST_DATABASE_URL to run the PostgreSQL integration suite")
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
    os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
    os.environ.setdefault("PROJECT_ID", "spectrum-test")
    os.environ.setdefault("JWT_SECRET", "0123456789abcdef0123456789abcdef")

    import psycopg
    from psycopg.rows import dict_row

    from core.bootstrap import migrate
    from core.passwords import encode_password

    migrate()
    connection = psycopg.connect(os.environ["TEST_DATABASE_URL"], row_factory=dict_row)
    yield connection
    connection.rollback()
    connection.close()


def seed_forty_eight(cursor):
    cursor.execute("DELETE FROM eyepiece_spectrum_entries")
    cursor.execute("DELETE FROM eyepiece_spectrum_batches")
    cursor.execute("DELETE FROM interschool_kits")
    cursor.execute("DELETE FROM mutual_certificates")
    cursor.execute("DELETE FROM optical_pairs")
    cursor.execute("DELETE FROM grid_readings")
    cursor.execute("DELETE FROM grid_scans")
    cursor.execute("DELETE FROM eyepieces")
    cursor.execute("DELETE FROM grid_standards")
    cursor.execute("DELETE FROM schools")
    cursor.execute(
        "INSERT INTO users(username,password,role) VALUES "
        "('operator',%s,'operator'),('admin',%s,'admin') ON CONFLICT DO NOTHING",
        ("pw", "pw"),
    )
    cursor.execute(
        "INSERT INTO schools(code,lab_name) VALUES ('QH-LAB','QH'),('HS-LAB','HS') "
        "ON CONFLICT DO NOTHING"
    )
    cursor.execute(
        "INSERT INTO grid_standards(code,pitch_um,trace_ref,valid_from,valid_until) "
        "VALUES ('GRID-Q15',50,'STONE-SCALE-Q15','2026-06-01','2027-01-31') "
        "ON CONFLICT DO NOTHING"
    )
    import numpy as np

    rng = np.random.default_rng(20261208)
    for index in range(48):
        code = f"EP-{index:02d}"
        nominal = 10.0 if index % 2 == 0 else 30.0
        school = "QH-LAB" if index % 2 == 0 else "HS-LAB"
        cursor.execute(
            "INSERT INTO eyepieces(code,school,aperture_hundredths,nominal_x,sleeve_family) "
            "VALUES (%s,%s,2320,%s,'plain') ON CONFLICT DO NOTHING",
            (code, school, nominal),
        )
        # One 30x lens with a marked-power mismatch, one lens with a real edge
        # ripple beyond the retest tolerance.
        if code == "EP-01":
            center, edge_pct = nominal * 1.035, 0.3
        elif code == "EP-03":
            center, edge_pct = nominal, RETEST_RIPPLE_PCT + 0.4
        else:
            center = nominal * float(rng.uniform(0.985, 1.015))
            edge_pct = float(rng.uniform(-0.8, 0.8))
        scan = code + "-SCAN"
        cursor.execute(
            "INSERT INTO grid_scans(code,eyepiece,slide,measured_on,export_ref,recorded_by) "
            "VALUES (%s,%s,'GRID-Q15','2026-12-08',%s,'operator') ON CONFLICT DO NOTHING",
            (scan, code, scan + "-grid.csv"),
        )
        cursor.executemany(
            "INSERT INTO grid_readings(scan,radius_hundredths,image_pitch_um) VALUES (%s,%s,%s) "
            "ON CONFLICT DO NOTHING",
            [
                (scan, r, round(PITCH_UM * (center + nominal * edge_pct / 100.0 * (r / 100.0) ** 2), 3))
                for r in POSITIONS
            ],
        )


def test_full_build_is_idempotent_and_reads_back_grades(conn):
    with conn.transaction():
        with conn.cursor() as cursor:
            seed_forty_eight(cursor)

    with conn.transaction():
        first = spectrum.build_spectrum(conn, "operator")
    assert first["reused"] is False and first["eyepiece_count"] == 48

    with conn.transaction():
        second = spectrum.build_spectrum(conn, "operator")
    assert second["reused"] is True
    assert second["batch_id"] == first["batch_id"]

    with conn.transaction():
        batches = conn.execute("SELECT count(*) AS n FROM eyepiece_spectrum_batches").fetchone()
        entries = conn.execute(
            "SELECT count(*) AS n, count(DISTINCT rank_no) AS ranks, "
            "min(rank_no) AS lo, max(rank_no) AS hi FROM eyepiece_spectrum_entries "
            "WHERE batch_id=%s", (first["batch_id"],),
        ).fetchone()
    assert batches["n"] == 1
    assert entries["n"] == entries["ranks"] == 48
    assert (entries["lo"], entries["hi"]) == (1, 48)

    with conn.transaction():
        docket = spectrum.latest_batch(conn)
    by_code = {e["eyepiece"]: e for e in docket["entries"]}
    mismatch = by_code["EP-01"]
    assert mismatch["calibration_state"] == "calibration_pending"
    assert mismatch["grade"] == "A"  # still ranked on its ripple, not hidden
    edge_case = by_code["EP-03"]
    assert edge_case["grade"] == "retest"

    # The read-back endpoint helpers expose every lens with rank and grade.
    with conn.transaction():
        fetched = spectrum.get_batch(conn, first["batch_id"])
    assert [e["rank_no"] for e in fetched["entries"]] == list(range(1, 49))


def test_failed_build_keeps_previous_spectrum_and_signed_records(conn):
    with conn.transaction():
        before = spectrum.latest_batch(conn)
        # A signed certificate and a sealed kit exist against the old data.
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO jobs(kind,payload,status,result) VALUES "
                "('compare_eyepiece_curves','{}'::jsonb,'succeeded','{}'::jsonb) RETURNING id"
            )
            job_id = cursor.fetchone()["id"]
            cursor.execute(
                "INSERT INTO optical_pairs(code,lending_scan,receiving_scan,pickup_on,return_on,submitted_by) "
                "VALUES ('PAIR-KEEP','EP-00-SCAN','EP-02-SCAN','2026-12-09','2026-12-20','operator') "
                "ON CONFLICT DO NOTHING"
            )
            cursor.execute(
                "INSERT INTO mutual_certificates(pair,job_id,witness_ref,discrepancy_pct,signed_by) "
                "VALUES ('PAIR-KEEP',%s,'WITNESS-KEEP',0.1,'admin') ON CONFLICT DO NOTHING",
                (job_id,),
            )
            cursor.execute(
                "INSERT INTO interschool_kits(pair,lending_eyepiece,crate_seal,aperture_hundredths,packed_by) "
                "VALUES ('PAIR-KEEP','EP-00','SEAL-KEEP',2320,'operator') ON CONFLICT DO NOTHING"
            )

    # New scan data arrives, but the next build fails mid-transaction.
    with conn.transaction():
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO grid_scans(code,eyepiece,slide,measured_on,export_ref,recorded_by) "
                "VALUES ('EP-00-SCAN-2','EP-00','GRID-Q15','2026-12-09','EP-00-SCAN-2.csv','operator') "
                "ON CONFLICT DO NOTHING"
            )
            cursor.executemany(
                "INSERT INTO grid_readings(scan,radius_hundredths,image_pitch_um) VALUES (%s,%s,%s) "
                "ON CONFLICT DO NOTHING",
                [("EP-00-SCAN-2", r, 500.0) for r in POSITIONS],
            )

    original_compute = spectrum.compute_entries

    def boom(_rows):
        raise RuntimeError("simulated build failure")

    spectrum.compute_entries = boom
    try:
        with pytest.raises(RuntimeError):
            with conn.transaction():
                spectrum.build_spectrum(conn, "operator")
    finally:
        spectrum.compute_entries = original_compute

    with conn.transaction():
        after = spectrum.latest_batch(conn)
        batch_count = conn.execute("SELECT count(*) AS n FROM eyepiece_spectrum_batches").fetchone()
        certificate = conn.execute(
            "SELECT pair FROM mutual_certificates WHERE pair='PAIR-KEEP'"
        ).fetchone()
        kit = conn.execute(
            "SELECT crate_seal FROM interschool_kits WHERE pair='PAIR-KEEP'"
        ).fetchone()

    assert after["id"] == before["id"]
    assert batch_count["n"] == 1
    assert certificate is not None and kit is not None

    # A successful rerun of the same (now changed) inputs publishes exactly one
    # new version; another identical rerun must not add a third version.
    with conn.transaction():
        rebuilt = spectrum.build_spectrum(conn, "operator")
    assert rebuilt["reused"] is False and rebuilt["batch_id"] != before["id"]
    with conn.transaction():
        again = spectrum.build_spectrum(conn, "operator")
    assert again["reused"] is True and again["batch_id"] == rebuilt["batch_id"]
    with conn.transaction():
        final_count = conn.execute("SELECT count(*) AS n FROM eyepiece_spectrum_batches").fetchone()
    assert final_count["n"] == 2
