# Credit Risk Intelligence & Predictive Analytics Platform

A validation-first credit-risk analytics platform: a Python engine on PostgreSQL 18, a FastAPI layer and a React web interface. It estimates default probabilities, compares Logistic Regression, a Weight-of-Evidence scorecard and LightGBM, calibrates and explains them, and simulates cutoff decisions under cost assumptions you set.

The platform is dataset-agnostic: each dataset is described by a specification file in `datasets/` (column mapping, types, roles, validation rules). The first dataset is the UCI **Default of Credit Card Clients** data (30,000 Taiwanese cardholders, April to September 2005, outcome in October 2005).

> **Status: complete (Phases 1 to 6).** Data foundation, SQL features with leakage tests, three validated models, explanations, monitoring, a fairness and robustness audit, dataset upload, and a web interface with Business and Analyst modes. 99 automated tests (engine, database and API). See [docs/PROGRESS.md](docs/PROGRESS.md), the [model card](docs/MODEL_CARD.md) and the [limitations](docs/LIMITATIONS.md).
>
> It supports analytical decisions. It does not approve or decline real applications and claims no regulatory compliance.

## Results on the UCI reference dataset

| | LightGBM (primary) | Logistic Regression | WoE scorecard |
|---|---|---|---|
| Test ROC-AUC (95% range) | 0.779 (0.764–0.794) | 0.763 (0.748–0.779) | 0.759 (0.744–0.775) |
| Test Brier score | 0.1343 | 0.1377 | 0.1392 |
| Cross-validated AUC on Train | 0.789 | 0.780 | 0.776 |

Test was read once, after everything was frozen. Predicted default rates match the actual rate in
every risk band. At the 16.7% risk limit (illustrative loss 5 : margin 1) LightGBM flags 42.8% of
Test accounts and catches 72.4% of defaults. The fairness audit finds every group of 100 or more
accounts, by sex and age band, within its guidelines; details in the [model card](docs/MODEL_CARD.md).

## What works now

| Area | State |
|---|---|
| PostgreSQL 18 in Docker, versioned SQL migrations | Done |
| UCI reference dataset: download with SHA-256 check, validation, loading with reconciliation, data-quality log | Done |
| Four-way stratified split (60/10/10/20), 5 CV folds, reproducible hash; partition guard that refuses Test outside the final evaluation | Done |
| 29 account features in a PostgreSQL materialised view; leakage and invariance tests | Done |
| **Upload your own dataset** (CSV or Excel): preview, column profile, missing/duplicate/unusual values, column mapping, outcome definition, validation, isolated storage in PostgreSQL | Done |
| Risk factors (information value, ranking power, tests), customer groups with 95% ranges, correlations, distributions, outliers, trends when a date exists | Done |
| Logistic Regression, WoE points scorecard and LightGBM; calibration; single-use Test evaluation with bootstrap ranges; frozen, hash-checked model bundle | Done |
| Customer risk explanations (scorecard reasons, TreeSHAP contributions), risk-limit simulator, stress scenarios, data-change (PSI) monitoring, early warnings | Done |
| Fairness audit by sex and age band, profile-only vs full feature comparison, payment-alignment (A1) sensitivity; none of them reads Test | Done |
| Web interface (React + FastAPI): Business Mode and Analyst Mode, light and dark themes, quick search, exports, printable report | Done |
| Model card and limitations | Done ([docs/MODEL_CARD.md](docs/MODEL_CARD.md), [docs/LIMITATIONS.md](docs/LIMITATIONS.md)) |

## The web application

A React interface over a small FastAPI layer. The API adds no modelling: it reads the saved
results of the Python engine and runs the same pipeline as the command line.

```
python -m cri serve          # http://127.0.0.1:8000
```

* **Business Mode**: Portfolio, Watchlist, Customer lookup, Alerts, Customer groups, Risk
  drivers, Risk limit simulator, Trust and fairness, Reports and exports, Datasets and uploads,
  Browse data.
* **Analyst Mode**: Model comparison, Validation and leakage, Monitoring and stress, Fairness and
  robustness, Factor statistics, Data health, plus the shared analysis pages with technical detail.
* Ctrl+K opens a quick search for pages, datasets and customer IDs; the sidebar can be collapsed.
* Light and dark themes (button at the top right).
* "Run all analyses" button for any dataset; an upload wizard that detects headers and
  separators, suggests the outcome, and blocks columns that give the outcome away.
* CSV exports and a printable one-page summary (use the browser's Save as PDF).
* Listens on this computer only. To use it from another device set `CRI_APP_PASSWORD` in
  `.env` and run `python -m cri serve --host 0.0.0.0`.

The built interface is committed in `web/dist`, so Node.js is only needed to change it:

```
cd web
npm install
npm run build        # or: npm run dev  (with python -m cri serve running)
```

`python -m cri app` is the same command (it replaced the earlier Streamlit dashboard, which has been removed).

## Two ways to use it

* **Business Mode** (default) answers a credit manager's questions in plain language: how risky is
  the portfolio, who needs review and why, what a different risk limit would cost, and whether the
  scores can be trusted.
* **Analyst Mode** (switch in the sidebar) shows the evidence: cross-validation, Test results with
  bootstrap ranges, calibration, leakage and partition checks, factor statistics, PSI and stress
  tests, the fairness audit, and model hashes.

## Upload your own dataset

Open **Datasets and uploads** in the sidebar and choose a CSV, Excel or text (`.data`, `.txt`) file with one row per loan or customer and a column that records default. The page shows what is in the file, suggests what each column is (risk factor, ID, outcome, date, sensitive, or do-not-use), and asks which outcome values mean default. Values such as "Current" can stay undecided: those rows are scored but never used to build or test the models. Columns recorded after the outcome (recoveries, total repaid) are excluded automatically when their names suggest it; check the rest.

Mark columns such as sex or age as *sensitive* to include them in the fairness audit; they are never model inputs. Then load the dataset and run all analyses. The file goes into its own PostgreSQL table under a key that starts with `u_`, and its results go into their own folder. The UCI reference dataset is never changed. Analyses that need a field the file does not have (for example a trend without a date column) say why they are unavailable instead of guessing.

## Getting started on Windows 11

You need three things installed once:

1. **Git**: <https://git-scm.com/download/win> (default options are fine).
2. **Python 3.12 or 3.13**: <https://www.python.org/downloads/windows/>. Tick *Add python.exe to PATH* during installation. Anaconda's Python also works.
3. **Docker Desktop** with the WSL 2 backend. First enable WSL 2: open PowerShell **as Administrator**, run `wsl --install`, and restart Windows when asked (if WSL is already present, run `wsl --update` instead). Then install Docker Desktop from <https://www.docker.com/products/docker-desktop/>, keep *Use WSL 2 instead of Hyper-V* ticked, start it and wait until it says *Engine running*. If Docker reports that virtualisation is disabled, enable *Intel VT-x* / *AMD-V (SVM)* in your BIOS settings.

Until Docker is ready you can still install the packages (steps 1 and 2) and run the tests that do not need a database: database tests are skipped automatically.

Check them in **PowerShell**:

```powershell
git --version
python --version
docker --version
docker compose version
```

### 1. Get the code and create a virtual environment

```powershell
cd $HOME\Documents
git clone https://github.com/Manoj-2212/Credit-Risk-Intelligence.git
cd Credit-Risk-Intelligence
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell refuses to run `Activate.ps1`, run this once and try again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Your prompt now starts with `(.venv)`. Activate it again in every new PowerShell window before running project commands.

### 2. Install the packages

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install -e .
```

### 3. Set the database password

```powershell
Copy-Item .env.example .env
notepad .env
```

Replace `change-me-to-a-long-random-password` with a password of your own and save. `.env` is ignored by Git, so it never leaves your computer.

### 4. Start PostgreSQL 18

```powershell
docker compose up -d
docker compose ps
```

Wait until the status shows `healthy` (about 10 seconds), then create the schemas:

```powershell
python -m cri init-db
```

### 5. Download, validate and load the data

```powershell
python -m cri fetch
python -m cri phase1
```

`fetch` downloads the official archive and refuses any file whose SHA-256 differs from the one recorded in `datasets/uci_credit_card.toml`. `phase1` validates and loads the file, writes the data-quality results and creates the split. The split hash should be:

```
08c9d9ea822de442333de809b49b07ebadb66eee19d25512621039834b836544
```

If your hash differs, tell me: the split is meant to be identical on every machine.

To try everything without the real file, use `python -m cri phase1 --synthetic`. The web application then shows a *Synthetic data* warning at the top of every page.

Then build the features, the analyses and the models:

```powershell
python -m cri phase2
```

On the real file this prints `Train partition: 18,000 accounts, default rate 22.12% (95% CI 21.52% to 22.73%)` and the feature SQL hash `7d2b5c0ef704dd256b5ac6a5363145b9473055b9027f14a1a9c2c4a7b0488d19`. Both should match on every machine.

```powershell
python -m cri phase3
```

`phase3` runs the risk-factor analysis, trains the three models, evaluates them once on the held-back Test partition, scores every account, runs monitoring, then the fairness and robustness checks. It takes about two minutes. On the real file it should report primary model LightGBM, risk limit 16.7%, and Test ROC-AUC LightGBM 0.779 (0.764 to 0.794), Logistic Regression 0.763, scorecard 0.759. If your figures differ, tell me. (The bundle's SHA-256 is printed too; it proves the saved models were not changed later, but it can differ between operating systems.)

### 6. Run the tests

```powershell
python -m pytest
```

Database tests create and drop their own temporary databases, so they never touch your loaded data. If Docker is not running, they are skipped and reported as skipped.

### 7. Open the web application

```powershell
python -m cri serve
```

Then open <http://127.0.0.1:8000>. Stop it with `Ctrl+C`. If a dataset still needs analyses, the
"Run all analyses" button at the top runs them.

### Everyday commands

| Command | What it does |
|---|---|
| `docker compose up -d` / `docker compose down` | Start / stop PostgreSQL (data is kept in a Docker volume) |
| `python -m cri status` | Which pipeline stages have run |
| `python -m cri ingest` | Re-validate and reload the source file (removes the old split) |
| `python -m cri split` | Recreate the split (removes the old segment analysis) |
| `python -m cri features` | Rebuild the feature views in PostgreSQL |
| `python -m cri eda` | Recompute the Train-only segment analysis |
| `python -m cri phase2` | `features` then `eda` |
| `python -m cri analyse` | Risk factors, customer groups and statistics (Train only) |
| `python -m cri models` | Train and freeze the three models (a new run allows a new Test evaluation) |
| `python -m cri evaluate` | Evaluate the frozen models once on Test |
| `python -m cri explain` / `monitor` | Score every account / run monitoring and stress scenarios |
| `python -m cri robustness` | Fairness audit, feature-set comparison and payment-alignment check (never reads Test) |
| `python -m cri phase3` | `analyse`, `models`, `evaluate`, `explain`, `monitor`, `robustness` |
| `python -m cri datasets` | List datasets; add `--dataset <key>` to any stage command to run it for an upload |
| `python -m cri serve` | Start the web application at http://127.0.0.1:8000 |
| `python -m pytest` | Run all tests |

### Troubleshooting

| Symptom | Fix |
|---|---|
| `Cannot connect to PostgreSQL at localhost:5433` | Start Docker Desktop, then `docker compose up -d` |
| `port is already allocated` when starting Docker | Another program uses 5433. Set `POSTGRES_PORT=5434` in `.env` and run `docker compose up -d` again |
| `Environment variable POSTGRES_PASSWORD is not set` | Step 3: create `.env` from `.env.example` |
| `password authentication failed` after changing `.env` | The password is fixed when the volume is first created. Either restore the old password or reset the database with `docker compose down -v` (this deletes the loaded data; reload with `phase1`) |
| `Download failed` | Download the zip from the UCI page manually and put `default of credit card clients.xls` in `data\raw\uci_credit_card\` |
| `ModuleNotFoundError: cri` | Activate the virtual environment and run `pip install -e .` |

## Project layout

```
config/app.toml           non-secret settings (paths, split shares, seed)
datasets/*.toml           dataset specifications: the only dataset-specific code
migrations/*.sql          numbered schema migrations, applied once each
src/cri/               the Python package
  spec.py                 load and check a dataset specification
  source.py               read and download source files
  validation.py           type conversion and validation rules -> findings
  profiling.py            label-free column and code profiles
  ingest.py               validate, load, reconcile, record
  split.py                four-way stratified split and CV folds
  features.py             generated SQL: clean, monthly and feature views; feature catalogue
  partitions.py           the only way to read labels; refuses Test before final evaluation
  eda.py                  Train-only segment default rates with Wilson intervals
  datasets.py             one Dataset description for specification files and uploads
  onboarding.py, uploads.py  read, profile, map, validate and load uploaded files
  binning.py, analysis.py risk factors, groups, correlations, distributions, outliers, trends
  modeling.py             preprocessing, Logistic Regression, scorecard, LightGBM, calibration, frozen bundle
  evaluation.py           single-use Test evaluation with bootstrap ranges
  explain.py, monitoring.py  scores, reasons, contributions; PSI, stress, early warnings
  robustness.py           fairness audit, feature-set comparison, payment-alignment sensitivity
  api/                    FastAPI layer: routes, result shaping, background runs
  pipeline.py             runs the stages in order (command line and Datasets page)
  synthetic.py            synthetic data in the source layout
  db.py, settings.py, logging_setup.py, artefacts.py, errors.py, cli.py
web/                      React + Vite interface; built output in web/dist (committed);
                          self-hosted Inter font in web/public/fonts (SIL Open Font License)
tests/                    unit, integration (PostgreSQL 18) and API tests
docs/                     progress log, decision record, model card, limitations
```

Data (`data/`), outputs (`artefacts/`), logs (`logs/`) and `.env` are never committed.

## Put it online (free, view-only demo)

The repository contains everything [Render](https://render.com) needs: a `Dockerfile` and a
`render.yaml`. While the image is built, a temporary PostgreSQL 18 runs the full pipeline on the UCI
data; the finished results are packed into the image, so the online copy needs no database.

1. Sign in at <https://dashboard.render.com> with GitHub.
2. Choose **New > Blueprint** and connect the `Credit-Risk-Intelligence` repository.
3. Choose **Deploy Blueprint** and wait for the service to show **Live**. Its address ends in `.onrender.com`.

The online copy is open to everyone (`CRI_PUBLIC_DEMO=1` in the `Dockerfile`). To ask visitors for a
password, set `CRI_PUBLIC_DEMO=0` and `CRI_APP_PASSWORD` in the service's environment settings.

Every later `git push` to `main` rebuilds and updates the online copy.

What to expect on the free plan: the app sleeps after 15 minutes without visitors and takes about a
minute to wake up. The online copy is **view-only**
(`CRI_READ_ONLY=1`): every page works, but uploads, new analysis runs and deletions are refused.
Use the app on your own computer for those.

To try the same image on your own computer first (Docker Desktop must be running):

```powershell
docker build -t cri-demo .
docker run --rm -p 8080:8000 cri-demo
```

Then open <http://localhost:8080>. Press Ctrl+C to stop.

## Running the full app on a server

To offer uploads online as well, run the normal setup on a server you control:

1. **Password.** Set `CRI_APP_PASSWORD` in `.env`. Without it the server refuses to listen on the
   network.
2. **HTTPS.** Put the app behind a reverse proxy that terminates HTTPS (for example Caddy or
   Nginx) and forwards to `python -m cri serve --host 0.0.0.0 --port 8000`. The sign-in cookie is
   marked secure when the proxy reports HTTPS.
3. **Database.** Keep PostgreSQL on 127.0.0.1 (the default in `docker-compose.yml`) with a long
   password in `.env`. Back up the Docker volume if uploads matter.
4. **Data and results.** Copy or rebuild `data/` and `artefacts/` on the server
   (`python -m cri fetch`, `phase1`, `phase2`, `phase3`). They are never in Git.
5. **One process.** Analyses run in a background thread of the web server, so run a single server
   process (no multiple workers).
6. **Read the limitations** ([docs/LIMITATIONS.md](docs/LIMITATIONS.md)): this is an analysis tool,
   not a lending decision system.

## Data source and licence

Yeh, I. (2009). *Default of Credit Card Clients* [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C55S3H>. Licensed under CC BY 4.0.

## Limitations

This demonstrates sound credit-model validation; it is not a production system. The data covers
existing cardholders of one bank in one period, so there is no out-of-time test and no rejected
applicants. Costs are illustrative, explanations show associations rather than causes, and the
fairness audit is a review aid, not a legal finding. The full list, with what would address each
point, is in [docs/LIMITATIONS.md](docs/LIMITATIONS.md).
