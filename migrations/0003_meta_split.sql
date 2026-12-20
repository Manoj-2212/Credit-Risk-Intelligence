-- Partition assignment (Blueprint v3, section 11.1). One row per entity per split.

CREATE TABLE meta.split_runs (
    split_id          uuid PRIMARY KEY,
    dataset_key       text        NOT NULL,
    ingest_run_id     uuid        NOT NULL REFERENCES meta.ingest_runs (run_id),
    seed              integer     NOT NULL,
    shares            jsonb       NOT NULL,
    cv_folds          smallint    NOT NULL CHECK (cv_folds >= 2),
    entity_rows       integer     NOT NULL CHECK (entity_rows > 0),
    assignment_sha256 char(64)    NOT NULL,
    library_versions  jsonb       NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX split_runs_dataset_idx ON meta.split_runs (dataset_key, created_at DESC);

CREATE TABLE meta.split_assignment (
    split_id   uuid     NOT NULL REFERENCES meta.split_runs (split_id) ON DELETE CASCADE,
    entity_id  bigint   NOT NULL,
    partition  text     NOT NULL CHECK (partition IN ('train', 'calibration', 'threshold', 'test')),
    cv_fold    smallint,
    PRIMARY KEY (split_id, entity_id),
    -- Only Train rows carry a CV fold.
    CHECK ((partition = 'train') = (cv_fold IS NOT NULL))
);
