-- Cross-tier eyepiece spectrum: rank every calibrated eyepiece by its
-- dimensionless relative edge ripple so 10x and 30x instruments are comparable.
-- A batch is an immutable version. A failed build rolls back, leaving the
-- previous version (and signed certificates / sealed kits) untouched.
CREATE TABLE eyepiece_spectrum_batches (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    input_sha256 text NOT NULL UNIQUE,
    eyepiece_count integer NOT NULL CHECK (eyepiece_count >= 0),
    status text NOT NULL DEFAULT 'published' CHECK (status IN ('published')),
    built_by text NOT NULL REFERENCES users(username),
    built_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE eyepiece_spectrum_entries (
    batch_id bigint NOT NULL REFERENCES eyepiece_spectrum_batches(id),
    eyepiece text NOT NULL REFERENCES eyepieces(code),
    scan text NOT NULL REFERENCES grid_scans(code),
    nominal_x numeric(4,1) NOT NULL,
    rank_no integer NOT NULL CHECK (rank_no > 0),
    grade text NOT NULL CHECK (grade IN ('A', 'B', 'retest')),
    calibration_state text NOT NULL
        CHECK (calibration_state IN ('calibrated', 'calibration_pending')),
    center_x numeric(10,6) NOT NULL,
    edge_x numeric(10,6) NOT NULL,
    relative_edge_ripple_pct numeric(9,6) NOT NULL,
    nominal_offset_pct numeric(9,6) NOT NULL,
    fit_rmse_x numeric(10,6) NOT NULL,
    flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (batch_id, eyepiece),
    UNIQUE (batch_id, rank_no)
);
CREATE INDEX spectrum_entries_rank
    ON eyepiece_spectrum_entries(batch_id, rank_no);
