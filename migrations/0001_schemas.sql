-- Schemas of the platform (Blueprint v3, section 8.1).
--   raw       one typed table per dataset, values exactly as delivered
--   clean     views that normalise special values (Phase 2)
--   features  feature views (Phase 2)
--   meta      runs, logs, split assignment, model registry
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS clean;
CREATE SCHEMA IF NOT EXISTS features;
CREATE SCHEMA IF NOT EXISTS meta;
