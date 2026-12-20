# Decision record

Each decision states what was decided, why, and what it costs. Decisions are changed only by adding a new entry that supersedes an old one. Blueprint v3 (Home Credit) remains the methodological baseline; entries here record what changed for this platform and dataset.

| # | Date | Decision | Why | Consequence |
|---|---|---|---|---|
| D1 | 2026-12-20 | PostgreSQL 18 is the only database | Fixed project decision | Startup checks the server version and refuses anything older |
| D2 | 2026-12-20 | Initial dataset: UCI Default of Credit Card Clients | Chosen by Manoj | Single wide table; behavioural scoring of existing cardholders rather than application scoring. Home Credit multi-table rules (bureau, instalment states, S2 set) are dropped |
| D3 | 2026-12-20 | Every dataset is described by a TOML specification; Python code never names a dataset's columns | Product requirement: configurable, not hardcoded | A new compatible dataset needs a new spec file, not code changes. TOML is read with Python's built-in `tomllib`, so no package is added |
| D4 | 2026-12-20 | Undocumented codes (repayment −2 and 0; education 0, 5, 6; marital status 0) are kept as delivered and flagged, never merged silently | Their meaning is not official; merging would hide an assumption | Treatment in models is decided in Phase 2 from Train-only evidence and logged |
| D5 | 2026-12-20 | Validation severities: error blocks the load; warning needs a recorded decision; info records an expected property | "Never drop rows silently" | A file with an unknown code or a type error loads nothing, but the failed run and its findings are still recorded and shown |
| D6 | 2026-12-20 | Raw table is recreated on each load inside one transaction, with row-count and per-column-sum reconciliation | Faithful, auditable load | Any mismatch rolls the whole load back. A new load invalidates the previous split |
| D7 | 2026-12-20 | Migrations are plain numbered SQL files with checksums; no migration framework | Simple, explainable, no extra dependency | An applied migration may not be edited; changes go in a new file |
| D8 | 2026-12-20 | psycopg 3 only; SQLAlchemy (listed in v3) is not used | No ORM or engine features are needed | One fewer dependency |
| D9 | 2026-12-20 | `xlrd` is added to read the official `.xls` file | The source is published only as `.xls` | Small, read-only dependency |
| D10 | 2026-12-20 | PostgreSQL is exposed on 127.0.0.1:5433, not 5432 | Avoids clashing with a locally installed PostgreSQL; not reachable from the network | Port can be changed in `.env` |
| D11 | 2026-12-20 | Synthetic data uses the same file layout and ingestion path, and is flagged as synthetic everywhere | Develop and test without the real file; never confuse generated values with findings | Every page shows a warning while synthetic data is loaded |
| D12 | 2026-12-20 | Split kept at 60/10/10/20, seed 42, 5 folds; hash computed from a canonical LF-only CSV | Blueprint v3 design still fits 30,000 rows (Calibration and Threshold-validation ≈ 660 defaults each) | Isotonic calibration is riskier at this size; the v3 simplest-wins rule handles it |
| D13 | 2026-12-20 | Portfolio Overview segment analysis (v3 M3 EDA) moves to Phase 2 | It needs the clean feature views; Phase 1 stays focused on a stable foundation | Phase 1 shows the partition panel only |
| D14 | 2026-12-20 (provisional) | 35 groups of identical records (70 rows) under different IDs are kept | 86% have all-zero bill and payment amounts, consistent with distinct inactive accounts rather than duplicated records; they are 0.23% of rows | 16 groups span more than one partition; the effect on Test results is negligible but recorded. Manoj may overrule |
| D15 | 2026-12-20 | The dashboard reads saved artefacts only and never queries the database or retrains | Blueprint v3 architecture | Pages work without database credentials; every page has a not-available state |
| D16 | 2026-12-20 | Page names unchanged; Cutoff Simulator frames the decision as an account action for existing cardholders | Population is existing cardholders | Wording, not methodology, changes |
| D17 | 2026-12-20 | Product name is "Credit Risk Intelligence" (full title "Credit Risk Intelligence & Predictive Analytics Platform"); "P2+" is not used anywhere in the product | Manoj's decision | Python package and command renamed from `p2plus` to `cri` (`python -m cri`); environment variable prefix `CRI_`; database, user and container named `cri`. Repository: Manoj-2212/Credit-Risk-Intelligence |
