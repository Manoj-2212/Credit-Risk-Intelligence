# Credit Risk Intelligence & Predictive Analytics Platform

A validation-first credit-risk analytics platform built on PostgreSQL 18 and Streamlit. It estimates default probabilities, compares Logistic Regression, a Weight-of-Evidence scorecard and LightGBM, calibrates and explains them, and simulates cutoff decisions under cost assumptions you set.

The platform is dataset-agnostic: each dataset is described by a specification file in `datasets/` (column mapping, types, roles, validation rules). The first dataset is the UCI **Default of Credit Card Clients** data (30,000 Taiwanese cardholders, April to September 2005, outcome in October 2005).

> **Status: Phase 1 (foundation and data) complete.** No model has been trained and no model metric exists yet. See [docs/PROGRESS.md](docs/PROGRESS.md).

## What works now

| Area | State |
|---|---|
| PostgreSQL 18 in Docker, versioned SQL migrations | Done |
| Download with SHA-256 check, validation against the dataset specification, loading with reconciliation | Done |
| Data-quality log (database and dashboard) | Done |
| Synthetic data in the same layout, for development without the real file | Done |
| Four-way stratified split (60/10/10/20) with 5 CV folds and a reproducible hash | Done |
| Clean and monthly SQL views; 29 account features in a PostgreSQL materialised view, with a recorded SQL hash | Done (Phase 2) |
| Partition guard: only Train labels can be read before final evaluation; every request is logged | Done (Phase 2) |
| Train-only segment analysis with Wilson 95% intervals, stored in PostgreSQL and shown on Portfolio Overview | Done (Phase 2) |
| Leakage and invariance tests (labels, held-out partitions, subsets, independent recomputation) | Done (Phase 2) |
| Dashboard: redesigned interface; Data Quality and Portfolio Overview complete; honest not-available states elsewhere | Done |
| Models, calibration, cutoff simulation, explanations, audit, stability | Phases 3 to 5 |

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

To try everything without the real file, use `python -m cri phase1 --synthetic`. The dashboard then shows a *Synthetic data* warning on every page.

Then build the features and the Train-only segment analysis:

```powershell
python -m cri phase2
```

On the real file this prints `Train partition: 18,000 accounts, default rate 22.12% (95% CI 21.52% to 22.73%)` and the feature SQL hash `7d2b5c0ef704dd256b5ac6a5363145b9473055b9027f14a1a9c2c4a7b0488d19`. Both should match on every machine.

### 6. Run the tests

```powershell
python -m pytest
```

Database tests create and drop their own temporary databases, so they never touch your loaded data. If Docker is not running, they are skipped and reported as skipped.

### 7. Open the dashboard

```powershell
python -m cri app
```

Then open <http://localhost:8501>. Stop it with `Ctrl+C`.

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
| `python -m cri app` | Start the dashboard |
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
  synthetic.py            synthetic data in the source layout
  db.py, settings.py, logging_setup.py, artefacts.py, errors.py, cli.py
  ui/                     design tokens, components and page views
app/main.py               Streamlit entry point and navigation
app/static/fonts/         self-hosted Inter font (SIL Open Font License, see OFL.txt)
app/modules/              one file per dashboard module
tests/                    unit, integration (PostgreSQL 18) and dashboard tests
docs/                     progress log and decision record
```

Data (`data/`), outputs (`artefacts/`), logs (`logs/`) and `.env` are never committed.

## Data source and licence

Yeh, I. (2009). *Default of Credit Card Clients* [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C55S3H>. Licensed under CC BY 4.0.

## Limitations

This is a demonstration of sound credit-model validation, not a production system. It makes no real lending decisions and claims no regulatory compliance. The data covers existing cardholders of one bank in one period, so there are no rejected applicants and no out-of-time validation is possible. Costs are illustrative assumptions. Explanations describe associations, not causes, and the audit of sensitive attributes is not a fairness guarantee.
