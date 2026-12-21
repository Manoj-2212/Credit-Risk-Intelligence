-- Dataset registry, uploaded datasets, analysis runs, models and scores (product transformation).

-- Uploaded datasets are a third kind of source.
ALTER TABLE meta.ingest_runs DROP CONSTRAINT ingest_runs_source_kind_check;
ALTER TABLE meta.ingest_runs ADD CONSTRAINT ingest_runs_source_kind_check
    CHECK (source_kind IN ('real', 'synthetic', 'uploaded'));

-- One row per dataset known to the platform. The specification-based UCI dataset is
-- registered too, so every dataset is listed in one place.
CREATE TABLE meta.datasets (
    dataset_key   text PRIMARY KEY CHECK (dataset_key ~ '^[a-z][a-z0-9_]{1,40}$'),
    name          text        NOT NULL,
    kind          text        NOT NULL CHECK (kind IN ('specification', 'uploaded')),
    source_file   text,
    source_sha256 char(64),
    config        jsonb       NOT NULL DEFAULT '{}'::jsonb,
    config_sha256 char(64),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

-- Train-only descriptive analysis beyond the Phase 2 segments: risk factors and statistics.
CREATE TABLE meta.analysis_runs (
    analysis_id      uuid PRIMARY KEY,
    dataset_key      text        NOT NULL,
    split_id         uuid        NOT NULL REFERENCES meta.split_runs (split_id),
    partitions       text[]      NOT NULL CHECK (partitions = ARRAY['train']),
    accounts         integer     NOT NULL,
    defaults         integer     NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE meta.risk_factors (
    analysis_id       uuid    NOT NULL REFERENCES meta.analysis_runs (analysis_id) ON DELETE CASCADE,
    feature           text    NOT NULL,
    information_value double precision,
    univariate_auc    double precision,
    spearman_rho      double precision,
    test_name         text,
    p_value           double precision,
    strength          text    NOT NULL,
    direction         text    NOT NULL,
    PRIMARY KEY (analysis_id, feature)
);

-- A model run: preprocessing, three models, calibrators and the risk limit, frozen
-- before the Test partition is read. test_evaluated_at is set once.
CREATE TABLE meta.model_runs (
    run_id             uuid PRIMARY KEY,
    dataset_key        text        NOT NULL,
    split_id           uuid        NOT NULL REFERENCES meta.split_runs (split_id),
    feature_columns    jsonb       NOT NULL,
    settings           jsonb       NOT NULL,
    primary_model      text        NOT NULL,
    risk_limit         double precision NOT NULL CHECK (risk_limit > 0 AND risk_limit < 1),
    frozen_sha256      char(64)    NOT NULL,
    created_at         timestamptz NOT NULL DEFAULT now(),
    test_evaluated_at  timestamptz
);
CREATE INDEX model_runs_dataset_idx ON meta.model_runs (dataset_key, created_at DESC);

CREATE TABLE meta.model_metrics (
    run_id     uuid    NOT NULL REFERENCES meta.model_runs (run_id) ON DELETE CASCADE,
    model      text    NOT NULL,
    partition  text    NOT NULL CHECK (partition IN ('train_cv', 'calibration', 'threshold', 'test')),
    metric     text    NOT NULL,
    value      double precision,
    ci_low     double precision,
    ci_high    double precision,
    PRIMARY KEY (run_id, model, partition, metric)
);

-- Calibrated probability of default for every account (label-free scoring).
CREATE TABLE meta.account_scores (
    run_id     uuid    NOT NULL REFERENCES meta.model_runs (run_id) ON DELETE CASCADE,
    entity_id  bigint  NOT NULL,
    model      text    NOT NULL,
    pd         double precision NOT NULL CHECK (pd >= 0 AND pd <= 1),
    risk_band  text    NOT NULL,
    PRIMARY KEY (run_id, model, entity_id)
);
