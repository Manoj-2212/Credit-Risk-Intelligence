# Product transformation plan (21 December 2026)

## Assessment of the Phase 2 product

| Area | Weakness |
|---|---|
| Audience | Every page speaks to a data scientist ("Wilson interval", "S0/S1", "partition"). A bank manager cannot tell how the portfolio is doing or what to look at. |
| Information architecture | Pages follow the pipeline (data → model → governance), not the questions a credit-risk team asks. Six of nine pages are placeholders. |
| Dataset scope | Only datasets with a hand-written TOML specification. No upload, no mapping, no switching. |
| Analysis depth | Segment default rates only. No ranking of risk factors, no statistics, no models, no monitoring. |
| Tables | Static HTML tables: no sorting, searching or filtering. |
| Explanations | Numbers are shown without saying what they mean or what to do about them. |

## Target product

**Two modes, one product.** Business Mode is the default and uses banking language. Analyst Mode adds the technical pages and details. The mode is switched in the sidebar and remembered in the URL.

| Business Mode page | Analyst Mode name | Answers | Replaces |
|---|---|---|---|
| Loan Portfolio | Portfolio Overview | How is the portfolio performing, how much is at risk, what needs attention? | Home + Portfolio Overview |
| Customer Groups | Segment Analysis | Which groups default more, and how sure are we? | Segments (part 1) |
| Risk Factors | Feature Associations | Which characteristics go with higher default? Payment history, utilisation, income and amounts | new |
| Compare Risk Models | Model Comparison | How well does each model rank risk, and can its predictions be trusted? | Model Comparison + Calibration |
| Lending Risk Limit | Cutoff Simulator | What happens to reviews, missed defaults and cost if the limit moves? | Cutoff Simulator |
| Customer Risk Explanation | Applicant Explainer | Why does this customer have this risk? | Applicant Explainer |
| Risk Monitoring | Drift and Stress Test | What is changing, what are the early warnings, what if conditions worsen? | Drift and Stress Test |
| Data Health | Data Quality | Can we trust the data? | Data Quality |
| Datasets | Datasets | Upload, map, validate, switch | new |
| (Analyst only) Statistical Analysis | | Correlations, distributions, tests, outliers | new |
| (Analyst only) Model Validation | | Cross-validation, ROC, calibration curves, coefficients, importance, bootstrap | Calibration (part) |
| (Analyst only) Features and Leakage | | Feature catalogue, SQL, partitions, access log, leakage controls | Phase 2 panels |

Every headline figure carries the same four-part explanation: what it means, why it matters, what this result indicates, what to look at next. The text is generated from the computed numbers, never written in advance.

## Dataset onboarding and isolation

1. Upload a CSV or Excel file (`openpyxl` is added for .xlsx, the only new package).
2. Preview, file facts, inferred column types, missing values, duplicates, unusual values.
3. Mapping: identifier (optional), outcome column, which outcome values mean default, good, or not yet known; business fields (loan amount or credit limit, outstanding balance, income, date, age); sensitive fields (kept out of models); excluded fields (for example, columns recorded after the outcome); and risk factors. Suggestions come from column names and are always editable.
4. Validation, with errors that block and warnings that need a decision.
5. Save: the configuration goes to `datasets/user/<key>.json` and `meta.datasets`. The data goes to its own table `raw.u_<key>`, with its own views and its own `artefacts/<key>/` folder. A key can never be `uci_credit_card` or reuse another dataset's key, so an upload cannot overwrite the UCI data or its results. Tests prove this.
6. Run analyses. The same partition rules, guard and pipeline run on the uploaded data. An analysis that needs a field the dataset lacks says which field and why it is unavailable.

## Analysis and modelling (all on real calculations)

- Descriptive label-based analysis (groups, factors, statistics) uses **Train only**, as before. The page says so in plain words: "analysis sample of 18,000 accounts; the rest is held back to test the models fairly".
- Models: Logistic Regression, WoE scorecard (reason codes in points) and LightGBM. Preprocessing is fitted inside Train; model settings are chosen by 5-fold cross-validation on Train; the calibrator is chosen on Calibration; the risk limit is verified on Threshold-validation; Test is read once, after freezing, with bootstrap intervals. The primary model is chosen by the Train cross-validation result, never by Test.
- Explanations: scorecard reason codes and SHAP contributions, written as sentences.
- Monitoring: changes in customer data (PSI between partitions, and month by month for UCI or by period when a date is mapped), model performance by partition, data-quality status, early warnings with thresholds, and stress scenarios computed on the scored portfolio.

## Database changes (migration 0005)

`meta.datasets` (registry), `meta.model_runs`, `meta.model_metrics`, `meta.account_scores`, `meta.analysis_runs`. The `meta.ingest_runs.source_kind` check also allows `uploaded`. Existing tables, data and the split are untouched; the UCI split hash must stay `08c9d9ea…6544`.

## Order of work

1. Migration and dataset registry; upload, profile, mapping, validation, isolated load
2. Generic analysis layer (groups, factors, statistics) for any dataset
3. Models, reliability, risk limit, single Test evaluation, scoring, explanations
4. Monitoring and stress scenarios
5. New interface: navigation, both modes, all pages, sortable and searchable tables
6. Tests (unit, PostgreSQL, upload, mapping, isolation, both modes), browser review, docs, push
