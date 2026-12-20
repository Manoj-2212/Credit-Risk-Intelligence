-- Ingestion runs, column mapping and the data-quality log.

CREATE TABLE meta.ingest_runs (
    run_id          uuid PRIMARY KEY,
    dataset_key     text        NOT NULL,
    source_kind     text        NOT NULL CHECK (source_kind IN ('real', 'synthetic')),
    source_file     text        NOT NULL,
    source_sha256   char(64)    NOT NULL,
    spec_sha256     char(64)    NOT NULL,
    source_rows     integer     NOT NULL CHECK (source_rows >= 0),
    loaded_rows     integer              CHECK (loaded_rows >= 0),
    status          text        NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    app_version     text        NOT NULL,
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    message         text
);
CREATE INDEX ingest_runs_dataset_idx ON meta.ingest_runs (dataset_key, started_at DESC);

CREATE TABLE meta.column_mapping (
    dataset_key     text    NOT NULL,
    ordinal         integer NOT NULL,
    source_column   text    NOT NULL,
    canonical_name  text    NOT NULL,
    column_type     text    NOT NULL,
    role            text    NOT NULL,
    description     text    NOT NULL DEFAULT '',
    PRIMARY KEY (dataset_key, canonical_name),
    UNIQUE (dataset_key, source_column)
);

CREATE TABLE meta.data_quality_log (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          uuid        NOT NULL REFERENCES meta.ingest_runs (run_id) ON DELETE CASCADE,
    dataset_key     text        NOT NULL,
    check_id        text        NOT NULL,
    title           text        NOT NULL,
    severity        text        NOT NULL CHECK (severity IN ('pass', 'info', 'warning', 'error')),
    column_name     text,
    affected_rows   bigint      NOT NULL DEFAULT 0 CHECK (affected_rows >= 0),
    share           double precision NOT NULL DEFAULT 0,
    detail          text        NOT NULL DEFAULT '',
    treatment       text        NOT NULL DEFAULT '',
    reason          text        NOT NULL DEFAULT '',
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX data_quality_log_run_idx ON meta.data_quality_log (run_id);
