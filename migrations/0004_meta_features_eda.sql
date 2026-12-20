-- Feature builds and Train-only exploratory analysis (Phase 2).

CREATE TABLE meta.feature_builds (
    build_id        uuid PRIMARY KEY,
    dataset_key     text        NOT NULL,
    ingest_run_id   uuid        NOT NULL REFERENCES meta.ingest_runs (run_id),
    sql_sha256      char(64)    NOT NULL,
    feature_rows    integer     NOT NULL CHECK (feature_rows >= 0),
    feature_columns jsonb       NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX feature_builds_dataset_idx ON meta.feature_builds (dataset_key, created_at DESC);

-- Every request for labelled rows by partition is logged; requests for Test are refused
-- outside the final evaluation (Blueprint v3, section 11.3).
CREATE TABLE meta.partition_access_log (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset_key   text        NOT NULL,
    split_id      uuid,
    purpose       text        NOT NULL,
    partitions    text[]      NOT NULL,
    granted       boolean     NOT NULL,
    rows_returned integer,
    accessed_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE meta.eda_runs (
    eda_id            uuid PRIMARY KEY,
    dataset_key       text        NOT NULL,
    split_id          uuid        NOT NULL REFERENCES meta.split_runs (split_id),
    feature_build_id  uuid        NOT NULL REFERENCES meta.feature_builds (build_id),
    partitions        text[]      NOT NULL CHECK (partitions = ARRAY['train']),
    accounts          integer     NOT NULL,
    defaults          integer     NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE meta.eda_segment_rates (
    eda_id        uuid     NOT NULL REFERENCES meta.eda_runs (eda_id) ON DELETE CASCADE,
    segment       text     NOT NULL,
    level         text     NOT NULL,
    level_order   smallint NOT NULL,
    accounts      integer  NOT NULL CHECK (accounts >= 0),
    defaults      integer  NOT NULL CHECK (defaults >= 0 AND defaults <= accounts),
    default_rate  double precision,
    ci_low        double precision,
    ci_high       double precision,
    small_sample  boolean  NOT NULL,
    PRIMARY KEY (eda_id, segment, level)
);
