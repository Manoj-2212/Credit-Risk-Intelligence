# Credit Risk Intelligence — Development Progress

The single source of continuity between sessions. Update it at the end of every working session.

## Current status (21 December 2026)

| Item | State |
|---|---|
| Phase | **Final: ready for deployment on one machine** (D44–D46). Watchlist review queue, UI fixes from Manoj's Windows screenshots, Streamlit removed, chart polish. 98 tests passed, 0 skipped. See README "Deployment checklist". D14 still provisional |
| Product name | Credit Risk Intelligence (full title: Credit Risk Intelligence & Predictive Analytics Platform). Python package and command: `cri` |
| Repository | github.com/Manoj-2212/Credit-Risk-Intelligence (private), branch `main` |
| Data | Official UCI file downloaded and verified; SHA-256 `30c6be3a…00933` recorded in the dataset specification |
| Results | Real models trained and tested once on Test (UCI): ROC-AUC LightGBM 0.779 (0.764–0.794), Logistic Regression 0.763 (0.748–0.779), scorecard 0.759 (0.744–0.775); Brier 0.1343 / 0.1377 / 0.1392; risk limit 16.7% |

## Final check (21 December 2026)

* Fixed the 10 issues found in Manoj's screenshots (D44, D45 and layout work), plus chart polish.
* Removed the Streamlit app, its tests and unused packages (D46). Full test suite: 98 passed,
  0 skipped. Every page checked in both themes at 1,100 × 600 and 1,366 × 768: no console errors,
  no overflowing cards, logo and mode switch always visible.

## Phase 6 outcome (21 December 2026)

* `docs/MODEL_CARD.md`: purpose, data, inputs, cross-validation and Test results, decision rule,
  calibration, explanations, fairness, stability, all from saved results of run eca7fc61.
* `docs/LIMITATIONS.md`: 17 limitations (data, models, fairness, uploads, software), each with
  what would address it.
* README: status, results table, web application as the main interface, updated commands and layout.

## Phase 5 outcome (21 December 2026)

* New stage `robustness` (`src/cri/robustness.py`, `python -m cri robustness`), part of `phase3` and
  "Run all analyses". Reads Train, Calibration and Limit check; never Test.
* Fairness (UCI, 6,000 held-back accounts): every judged group within the guidelines. Sex: flagged
  41.0% of women vs 44.9% of men, not-flagged ratio 0.93, defaults caught 74.2% vs 73.5%. Age 60+
  (68 accounts) is too small to judge and is under-predicted (26.5% vs 38.2% actual).
* Feature sets: best cross-validated AUC 0.789 with all 29 factors vs 0.629 with the 5 profile
  factors. S2 does not apply to UCI.
* A1: rebuilding the payment features with same-month alignment changes 5 features and CV AUC by at
  most 0.0007.
* Interface: Portfolio hero banner, customer risk dial, Ctrl+K search, skeletons, collapsible sidebar,
  "Trust and fairness" (Business) and "Fairness and robustness" (Analyst) pages.
* Tests: 182 passed, 0 skipped (new: fairness rules unit test, robustness integration test).

## React web application outcome (21 December 2026)

* Review of 48145a4 (findings doc shared with Manoj) led to: in-app "Run all analyses", upload
  reading and outcome-suggestion fixes, a leakage block for near-perfect single factors, held-out
  headline figures, expected loss separated from the upper bound, CSV exports, a printable report,
  localhost-only serving with an optional password.
* `src/cri/api/` (FastAPI): `app.py` routes, `service.py` result shaping, `jobs.py` background runs.
* `web/` (React 19, Vite 8, Recharts, lucide icons): 15 screens; built output committed in `web/dist`.
* Tests: 180 passed, 0 skipped (6 new upload-reading tests, 3 API integration tests).
* Upload checks on real public files after the fixes: German Credit `.data` (space-separated, no
  header) and the 1/2-coded credit file load with correct suggestions; UCI original `.xls` reads its
  second header row.

## Product transformation outcome (21 December 2026)

Built: dataset abstraction for specification files and uploads; upload flow (CSV/Excel, profile, mapping, outcome definition, validation, isolated load into PostgreSQL); risk-factor analysis, customer groups, statistics and trends; Logistic Regression, WoE scorecard and LightGBM with calibration, single-use Test evaluation, frozen hash-checked bundle; scores, reasons and TreeSHAP contributions; monitoring (PSI, performance by partition, stress, factor what-ifs, early warnings); new interface with Business Mode (default) and Analyst Mode, 9 business pages and 3 analyst tools. Decisions D26–D33.

Verified in the sandbox (PostgreSQL 18):

| Check | Outcome |
|---|---|
| Full test suite | 171 passed, 0 skipped (UI tests run every page in both modes on real pipeline results for UCI-layout and uploaded data) |
| UCI split hash | Unchanged: 08c9d9ea…6544 |
| Model run on the real file | CV AUC LightGBM 0.789, Logistic 0.780, scorecard 0.776; primary LightGBM; LightGBM 88 rounds; Logistic C 0.1; 11 scorecard characteristics; all calibrators identity |
| Retraining | Same bundle SHA-256 (5833e26e…fe9e) on a second run |
| Upload through the browser | A 999-row public loan file: mapped, validated, loaded and all analyses run; every page rendered in both modes |

Carried forward: A1 payment-alignment sensitivity run; D14 still provisional; feature-set (S0/S1/S2) comparison; fairness audit page for sensitive columns; model card.

## Phase 1 outcome

Built: dataset specification (`datasets/uci_credit_card.toml`), settings and `.env` handling, PostgreSQL 18 Docker setup, checksummed SQL migrations, source download with hash check, validation engine, profiling, ingestion with reconciliation, synthetic data generator, four-way split with CV folds, structured logging, CLI, Streamlit design system and eight-module shell, complete Data Quality module, partition panel in Portfolio Overview.

Verified on the real file (2026-12-20, PostgreSQL 18.7):

| Check | Outcome |
|---|---|
| Rows / columns | 30,000 rows, 25 columns; independent row count equals rows read; database totals equal source totals |
| Header layout | Two header rows (X1..X23, Y, then names); `header_row = 1` correct |
| `PAY_0` then `PAY_2` (no `PAY_1`) | Confirmed |
| Undocumented repayment codes | −2 and 0 present in all six months (m1: −2 = 2,759, 0 = 14,737) |
| Undocumented education / marital codes | Education 0 = 14, 5 = 280, 6 = 51; marital status 0 = 54 |
| Negative bill amounts | 590 to 688 rows per month; lowest −339,603 |
| Identifier | Unique |
| Identical records under different IDs | 70 rows in 35 groups; 86% have all-zero amounts (decision D14, provisional) |
| Repayment code 1 ("delay 1 month") | 3,688 rows in September but only 28, 4, 2, 0, 0 in August to April. The coding of the monthly status appears to differ between September and earlier months, so status codes must not be assumed comparable across months (Phase 2 item) |
| Default rate | 6,636 of 30,000 = 22.12% |
| Split | Train 18,000 (3,982 defaults), Calibration 3,000 (664), Threshold-validation 3,000 (663), Test 6,000 (1,327). SHA-256 `08c9d9ea822de442333de809b49b07ebadb66eee19d25512621039834b836544` |

Tests: 62 passing (39 unit, 8 PostgreSQL 18 integration, 15 dashboard). Dashboard reviewed in a browser at 1440 px.

Open items carried to Phase 2: month-to-month comparability of repayment codes (code 1 almost only in September); treatment of undocumented codes in models (D4); payment-to-bill alignment assumption; Manoj to confirm D14 and run Phase 1 on Windows (the split hash must match). Manoj's PC (ready): Windows 11, Git 2.53, Python 3.13.3, Docker 29.10.2, Docker Compose 5.8.1.

## Phase 2 outcome

Built: `features.py` generates SQL from the dataset specification for a clean view, a long monthly view and a per-account materialised view with 29 features (S0 profile-only: 5; S1 profile plus six-month behaviour: 29), plus a separate audit view for sex and age. `partitions.py` is the only path to labels and refuses Test. `eda.py` computes Train-only segment default rates with Wilson intervals. Migration `0004` adds `meta.feature_builds`, `meta.partition_access_log`, `meta.eda_runs` and `meta.eda_segment_rates`. Commands: `python -m cri features`, `eda`, `phase2`. The Streamlit interface was redesigned (D25) and Portfolio Overview completed.

Verified on the real file (2026-12-20, PostgreSQL 18.7):

| Check | Outcome |
|---|---|
| Feature view | 30,000 rows, 29 features; SQL SHA-256 `7d2b5c0ef704dd256b5ac6a5363145b9473055b9027f14a1a9c2c4a7b0488d19`, identical on rebuild |
| Train portfolio | 18,000 accounts, 3,982 defaults, 22.12% (95% CI 21.52% to 22.73%) |
| Strongest segments (Train, descriptive) | Latest status "2 months late" 69.5% vs "No consumption" 12.5%; worst 6-month delay 3+ months 61.8% vs none 11.4%; credit limit NT$10k–50k 36.8% vs NT$270k+ 12.9% |
| Small samples | 4 of 36 levels flagged (education other/unknown, marital other/unknown, 3+ months late latest, inactive all six months) |
| Missing by design | `months_since_delay2plus` NULL for 72.1% (never 2+ months late); payment ratios NULL when no bill was due |
| Extreme values | Payment ratios up to 4,444; capping is a Phase 3 fold-level step (D21) |

Tests: 85 passing (unit, PostgreSQL 18 integration, dashboard). New Phase 2 tests: feature SQL never references the target, sex or age; independent pandas recomputation of 200 accounts (relative tolerance 1e-9); label invariance; subset invariance; partition guard and log; EDA unchanged when every non-Train label is flipped; reingest drops stale feature views; Wilson intervals match statsmodels; Portfolio Overview and Home render real artefacts and honest empty states. Dashboard reviewed in a browser at 1440 and 1366 px.

Carried to Phase 3: fold-level imputation and capping; payment-alignment sensitivity (A1); revisit the 10:1 illustrative cost ratio at a 22% default rate; D14 still provisional.

## Fixed decisions (carried forward, do not reopen without a technical reason)

- Stack: Python, PostgreSQL 18 (never MySQL), Streamlit, pandas, NumPy, SciPy, statsmodels, scikit-learn, LightGBM, SHAP, pytest, Docker.
- Models: Logistic Regression, WoE scorecard, LightGBM.
- Eight dashboard modules, names unchanged: Data Quality, Portfolio Overview, Model Comparison, Calibration, Cutoff Simulator, Segments and Audit, Drift and Stress Test, Applicant Explainer.
- Modular monolith; one-way batch pipeline; dashboard reads saved artefacts only and never retrains.
- From v3, unchanged: four-way stratified split 60/10/10/20, seed 42, 5 CV folds inside Train, split hash; calibrator candidates identity / Platt / isotonic chosen on the Calibration partition; threshold t* = P/(P+L) verified on Threshold-validation; primary metrics ROC-AUC, Brier, expected cost; simple row bootstrap (2,000) and paired bootstrap; guarded single use of Test with frozen.json; WoE conventions (+0.5 smoothing, all betas negative, 600 points at good:bad 50:1, PDO 20, reason codes by shortfall); sensitive attributes excluded from inputs and audited; no invented results.
- New from the 20 Dec brief: the platform is dataset-agnostic through a declarative dataset specification (column mapping, types, roles, validation rules, special codes). Synthetic data is allowed for development and tests.

## Changes required by the switch to UCI Default of Credit Card Clients

Facts below marked [UCI] are from the official UCI page (dataset 350, read 20 Dec 2026). [PUB] = common public interpretation, [VERIFIED] = checked on the downloaded file in Phase 1 (see Phase 1 outcome).

| # | Area | Home Credit (v3) | UCI (new) | Consequence |
|---|---|---|---|---|
| 1 | Source and licence | Kaggle, no redistribution, 7 CSV tables, ~2.6 GB | [UCI] one file `default of credit card clients.xls` (5.3 MB), 30,000 rows, 23 features + ID + target, CC BY 4.0 | Download script with SHA-256 check; attribution in README. Reading `.xls` needs the small `xlrd` reader package (only addition) |
| 2 | Structure | Seven related tables, multi-table SQL history | One wide table: static profile + six monthly blocks (status, bill, paid) | Bureau, instalment state logic (A/B/C/E), POS/card rules and their tests are removed. SQL work becomes: typed raw table, clean view, a long monthly view (unpivot), and window-function aggregates (utilisation, payment ratios, delinquency counts, trends) |
| 3 | Time | Relative day offsets, no calendar | [UCI] real months April–September 2005; target is the following month (October) | Observation point = end of September 2005. All clients share one window, so out-of-time validation is still impossible. New and genuine: month-over-month input distribution comparisons (Page 7) |
| 4 | Timing uncertainty | Many uncertain fields, S2 sensitivity set | Few: (a) [UCI] "amount of previous payment" in month m: which bill it pays is ambiguous [VERIFIED]; (b) whether the September status was known at decision time is assumed | S2 and comparison A4(b) are dropped. Features treat payment-to-bill alignment as a documented assumption with a sensitivity check |
| 5 | Coding conventions | 365243 sentinel, XNA/XAP | [UCI] repayment scale −1 = pay duly, 1–9 = months of delay; the file also contains −2 and 0, which are undocumented ([PUB] −2 = no consumption, 0 = revolving/minimum paid) [VERIFIED]. EDUCATION 0, 5, 6 and MARRIAGE 0 undocumented [VERIFIED]. Column `PAY_0` followed by `PAY_2` (no `PAY_1`) [VERIFIED]. Negative bill amounts (credit balances) [VERIFIED]. Two header rows in the file [VERIFIED] | The v3 special-value procedure (detect, represent, flag, use consistently, document) is kept and applied to these codes. Repayment status is kept as ordered codes plus a derived "months delinquent" value; undocumented codes get their own WoE bin and a flag |
| 6 | Population | New loan applicants (approved only) | Existing credit-card holders in Taiwan | This is behavioural scoring, not application scoring. Page names stay; the decision on Page 5 is framed as an account action (for example, decline a limit increase or flag for review). Selection bias still applies: only issued cards |
| 7 | Bad rate and size | ~8% bads, 307k rows | [PUB] about 22% bads (≈6,636 of 30,000) [VERIFIED] | Partitions ≈ Train 18,000 / Calibration 3,000 (~660 bads) / Threshold 3,000 / Test 6,000 (~1,330 bads). Design kept; isotonic overfitting risk is higher, handled by the simplest-wins rule. Accuracy baseline becomes ~78%. The 10:1 cost default will be revisited in Phase 3 because at 22% bads it rejects a large share (still an illustrative assumption) |
| 8 | Sensitive attributes | CODE_GENDER, DAYS_BIRTH | SEX, AGE | Excluded from inputs, used in the audit and in comparison A4(d). MARRIAGE and EDUCATION remain inputs, stated as a limitation (as family status was before) |
| 9 | Feature-set comparisons | S0 app-only vs S1 history; no-EXT_SOURCE | S0 = profile only (limit, education, marriage) vs S1 = profile + six-month behaviour | A4(a) kept with new meaning; A4(c) dropped (no EXT_SOURCE); A4(d) kept |
| 10 | Stability (Page 7) | Train vs Test; labelled vs Kaggle unlabelled test | No unlabelled population | Train vs Test PSI, plus month-over-month PSI of inputs (April vs September), plus simulated shift and stress scenarios. Still never called temporal drift monitoring of model performance |
| 11 | Identifiers | SK_ID_CURR per loan | ID per client [VERIFY uniqueness; check duplicate rows ignoring ID] | Exact duplicates logged; policy decided on evidence |

Everything not listed above is unchanged from v3.

## Phase plan (revised)

| Phase | Delivers |
|---|---|
| 1. Foundation and data | Repository, configuration, dataset specification, PostgreSQL 18 in Docker, migrations, ingestion, validation and data-quality log, synthetic data generator, split, logging, Streamlit design system and 8-page shell, working Data Quality page, tests |
| 2. Features, EDA and leakage | Clean and monthly views, SQL features, Train-only EDA, Portfolio Overview page, leakage and invariance tests, reconciliation |
| 3. Models and validation | CV framework, LR, scorecard, LightGBM, calibration, threshold verification, freeze, single Test evaluation |
| 4. Dashboard core | Model Comparison, Calibration, Cutoff Simulator, Applicant Explainer (scorecard) complete |
| 5. Advanced | Feature-set comparisons, segments and audit, SHAP, stability and stress |
| 6. Documentation | README, model card, limitations, optional extras |

## Phase 1 plan (as approved)


**Objective.** A clean, tested foundation that loads the UCI data into PostgreSQL 18, validates it against a declarative dataset specification, records every data-quality decision, creates the hashed split, and serves a styled eight-page Streamlit application whose Data Quality page is fully working and whose other pages show honest not-yet-available states.

**Planned work.**
1. Repository skeleton: `src/cri/` package, `pyproject.toml`, pinned `requirements.lock`, `.env.example`, `.gitignore`, README, `docs/PROGRESS.md`, `docs/DECISIONS.md`.
2. Configuration: settings from environment variables (database credentials never in code); application config in TOML (read with Python's built-in `tomllib`, no new package).
3. Dataset specification `datasets/uci_credit_card.toml`: raw-to-canonical column mapping (e.g. `PAY_0` → `status_m1`), types, roles (id, target, profile, monthly, sensitive), allowed values, documented and undocumented codes, month order.
4. Docker Compose with `postgres:18`, health check and named volume.
5. Database migrations: numbered SQL files with a `meta.schema_migrations` table and a small runner (no extra framework). Schemas `raw`, `clean`, `meta`.
6. Ingestion: local file or download, SHA-256 check, header handling, mapping, type checks, `COPY` into `raw`, row-count reconciliation; fails loudly, never drops rows silently.
7. Validation and data quality: rule engine driven by the specification; results to `meta.data_quality_log` and Parquet artefacts for the dashboard.
8. Synthetic data generator that conforms to the same specification (used by tests and to run the app before the real file is present).
9. Split: 60/10/10/20 stratified, seed 42, 5 folds in Train, stored in `meta.split_assignment`, exported CSV and SHA-256.
10. Structured logging (JSON lines to file, readable console output) and a small exception hierarchy.
11. Streamlit: design tokens (restrained palette, typography, spacing), shared components (page header, KPI tile, data table, status badge, empty/loading/error states), navigation for all eight pages, Data Quality page complete.
12. Command-line entry point: `python -m cri <stage>` (init-db, ingest, validate, split, app).

**Testing.** Unit tests (config, specification parsing, each validation rule, special codes, split proportions and hash stability, synthetic generator), integration tests against a real PostgreSQL 18 container (migrations, ingestion, reconciliation), and Streamlit `AppTest` smoke tests (every page loads; every empty state shows its message and no numbers). I run the suite here against PostgreSQL 18 before handing over; Manoj then runs it on Windows 11.

**Completion criteria.** Loaded rows equal source rows; every [VERIFIED] item in the table above has a recorded outcome; every data-quality decision has a count and a reason; split hash recorded; all tests pass on both machines; app runs on Windows with the documented commands; self-review done against this list.

## Session log

- 2026-12-20: Reviewed Blueprint v3 and Review Pack; recorded the UCI-driven changes and the Phase 1 plan.
- 2026-12-20: Built and tested Phase 1; verified the real UCI file.
- 2026-12-20: Renamed the product to Credit Risk Intelligence (package `cri`, decision D17), re-ran the real-data pipeline (identical split hash) and all 62 tests, pushed to Manoj-2212/Credit-Risk-Intelligence.
- 2026-12-20: Manoj verified Phase 1 on Windows 11 (62 tests, matching split). Built Phase 2 (features, partition guard, Train-only EDA, leakage tests, D18–D24) and the interface redesign (D25); 85 tests passing; pushed.
- 2026-12-21: Final check: screenshot fixes, Streamlit removed, deployment checklist; 98 tests passing; pushed.
- 2026-12-21: Phase 6 documentation (model card, limitations, README); project complete; pushed.
- 2026-12-21: React + FastAPI interface (D34–D37), then Phase 5 (fairness, feature sets, A1) and the interface upgrade (D38–D42); 182 tests passing; pushed.
- 2026-12-21: Product transformation (Manoj's request): built uploads, analysis, three models, explanations, monitoring and the two-mode interface; 171 tests passing; pushed.
- 2026-12-22: Online demo prepared: Dockerfile, render.yaml and a view-only mode (D47); 99 tests passing.
