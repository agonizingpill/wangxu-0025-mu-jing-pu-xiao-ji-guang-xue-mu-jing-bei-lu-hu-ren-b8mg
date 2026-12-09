"""Set up trace glass and mixed-tier (10x / 30x) teaching eyepiece scans.

The morning run ranks 10x and 30x eyepieces together on their *relative* edge
ripple. Two lenses below share an identical relative ripple (0.8% of nominal)
so the spectrum must place them in the same grade even though their nominal
powers differ threefold. HS-DRIFT carries a marked-power mismatch and stays
visible with a calibration-pending state; HS-EDGE exceeds the ripple tolerance
and lands in retest.
"""

POSITIONS = (0, 20, 40, 50, 60, 80, 100)
SCAN_DATE = "2026-11-27"

# (code, school, aperture hundredths, nominal x, sleeve, centre magnification,
#  relative edge ripple as a fraction of nominal, e.g. 0.008 -> 0.8%)
LENSES = (
    ("QH-E10", "QH-LAB", 2320, 10, "plain", 10.01, 0.008),
    ("HS-E10", "HS-LAB", 2320, 10, "plain", 10.04, 0.004),
    ("HS-W30", "HS-LAB", 3000, 10, "plain", 10.02, 0.008),
    ("HS-DRIFT", "HS-LAB", 2320, 10, "plain", 10.39, 0.008),
    # Genuine 30x tier: QH-X30 matches the 10x lenses' 0.8% relative ripple
    # (same B grade), HS-X30 matches HS-E10's 0.4% ripple (same A grade).
    ("QH-X30", "QH-LAB", 2320, 30, "plain", 30.02, 0.008),
    ("HS-X30", "HS-LAB", 2320, 30, "plain", 30.05, 0.004),
    # Marked 30x but the centre actually measures ~31x: calibration pending,
    # still graded and visible on the spectrum.
    ("HS-X30-MIS", "HS-LAB", 2320, 30, "plain", 31.02, 0.003),
    # Real edge response beyond the retest tolerance (1.2% relative ripple).
    ("HS-EDGE", "HS-LAB", 2320, 10, "plain", 10.0, 0.012),
)


def seed(conn):
    conn.execute(
        """
        INSERT INTO schools(code,lab_name) VALUES ('QH-LAB','青晖学校光学社'),
              ('HS-LAB','河实中学物理准备室') ON CONFLICT (code) DO NOTHING
        """
    )
    conn.executemany(
        """
        INSERT INTO eyepieces(code,school,aperture_hundredths,nominal_x,sleeve_family)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT (code) DO NOTHING
        """,
        [(code, school, aperture, nominal, sleeve)
         for code, school, aperture, nominal, sleeve, _center, _ripple in LENSES],
    )
    conn.execute(
        """
        INSERT INTO grid_standards(code,pitch_um,trace_ref,valid_from,valid_until)
        VALUES ('GRID-Q15',50,'STONE-SCALE-Q15','2026-06-01','2027-01-31')
        ON CONFLICT (code) DO NOTHING
        """
    )
    with conn.cursor() as cursor:
        for code, _school, _aperture, nominal, _sleeve, center, ripple in LENSES:
            scan = code + "-SCAN"
            cursor.execute(
                """
                INSERT INTO grid_scans(code,eyepiece,slide,measured_on,export_ref,recorded_by)
                VALUES (%s,%s,'GRID-Q15',%s,%s,'operator') ON CONFLICT (code) DO NOTHING
                """, (scan, code, SCAN_DATE, scan + "-grid.csv"),
            )
            # Quadratic field response: ripple is relative to the nominal power,
            # so 10x and 30x lenses sharing `ripple` show identical curvature
            # when expressed as a percentage of nominal.
            cursor.executemany(
                """
                INSERT INTO grid_readings(scan,radius_hundredths,image_pitch_um) VALUES (%s,%s,%s)
                ON CONFLICT (scan,radius_hundredths) DO NOTHING
                """,
                [
                    (scan, r, round(50 * (center + nominal * ripple * (r / 100) ** 2), 3))
                    for r in POSITIONS
                ],
            )
