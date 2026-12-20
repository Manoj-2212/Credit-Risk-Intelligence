"""Command-line entry point: python -m cri <command>.

Commands
  init-db      apply database migrations (checks the server is PostgreSQL 18)
  fetch        download the active dataset's source file into data/raw/
  synthetic    write a synthetic source file in the same layout
  ingest       validate and load the source file, write data-quality artefacts
  split        create the four-way split and CV folds
  phase1       ingest + split in one go
  features     build the clean views and the feature materialised view
  eda          Train-only segment analysis for the Portfolio Overview
  phase2       features + eda
  status       show which pipeline stages have produced output
  app          start the Streamlit dashboard
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from cri import __version__, artefacts
from cri.errors import CRIError
from cri.logging_setup import configure_logging, get_logger
from cri.settings import load_database_settings, load_settings
from cri.spec import load_spec

log = get_logger("cli")


def _synthetic_path(settings, spec) -> Path:
    return settings.data_dir / "synthetic" / f"{spec.key}_synthetic.csv"


def _resolve_source(args, settings, spec) -> tuple[Path, str]:
    from cri.source import default_source_path

    if args.synthetic:
        path = _synthetic_path(settings, spec)
        if not path.is_file():
            from cri.synthetic import write_source_csv

            write_source_csv(spec, path)
            log.info("Synthetic source written", extra={"ctx": {"path": str(path)}})
        return path, "synthetic"
    path = Path(args.path) if args.path else default_source_path(spec, settings.data_dir)
    return path, "real"


def cmd_init_db(args, settings) -> int:
    from cri.db import apply_migrations, connect

    with connect(load_database_settings(settings.root)) as conn:
        applied = apply_migrations(conn, settings.migrations_dir)
        version = conn.execute("SHOW server_version").fetchone()[0]
    print(f"PostgreSQL {version}: {len(applied)} migration(s) applied" + (f": {', '.join(applied)}" if applied else ""))
    return 0


def cmd_fetch(args, settings) -> int:
    from cri.source import fetch_source, sha256_of

    spec = load_spec(settings.dataset_spec_path())
    path = fetch_source(spec, settings.data_dir, force=args.force)
    print(f"Source file: {path}\nSHA-256:     {sha256_of(path)}")
    return 0


def cmd_synthetic(args, settings) -> int:
    from cri.synthetic import write_source_csv

    spec = load_spec(settings.dataset_spec_path())
    path = write_source_csv(spec, _synthetic_path(settings, spec), n_rows=args.rows, seed=args.seed)
    print(f"Synthetic source written: {path} ({args.rows:,} rows, seed {args.seed})")
    return 0


def cmd_ingest(args, settings) -> int:
    from cri.ingest import run_ingest

    spec = load_spec(settings.dataset_spec_path())
    path, kind = _resolve_source(args, settings, spec)
    result = run_ingest(settings, load_database_settings(settings.root), spec, path, kind)
    counts = {}
    for f in result.findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    print(f"Loaded {result.rows:,} rows ({kind} data) into raw.{spec.raw_table}. Run {result.run_id}")
    print("Checks: " + ", ".join(f"{counts.get(s, 0)} {s}" for s in ("pass", "info", "warning", "error")))
    return 0


def cmd_split(args, settings) -> int:
    from cri.split import run_split

    spec = load_spec(settings.dataset_spec_path())
    result = run_split(settings, load_database_settings(settings.root), spec)
    print(result.summary.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print(f"Split {result.split_id}\nSHA-256 {result.sha256}")
    return 0


def cmd_phase1(args, settings) -> int:
    cmd_ingest(args, settings)
    return cmd_split(args, settings)


def cmd_features(args, settings) -> int:
    from cri.features import run_features

    spec = load_spec(settings.dataset_spec_path())
    out = run_features(settings, load_database_settings(settings.root), spec)
    cat = out["catalog"]
    print(f"Built {out['rows']:,} feature rows, {len(cat)} features "
          f"(S0: {int(cat['in_s0'].sum())}, S1: {int(cat['in_s1'].sum())}). SQL SHA-256 {out['sql_sha256']}")
    return 0


def cmd_eda(args, settings) -> int:
    from cri.eda import run_eda

    spec = load_spec(settings.dataset_spec_path())
    out = run_eda(settings, load_database_settings(settings.root), spec)
    k = out["kpis"].iloc[0]
    print(f"Train partition: {int(k.accounts):,} accounts, default rate {k.default_rate:.2%} "
          f"(95% CI {k.ci_low:.2%} to {k.ci_high:.2%}); {len(out['rates'])} segment levels written")
    return 0


def cmd_phase2(args, settings) -> int:
    cmd_features(args, settings)
    return cmd_eda(args, settings)


def cmd_status(args, settings) -> int:
    spec = load_spec(settings.dataset_spec_path())
    stages = artefacts.read_manifest(settings.dataset_artefacts(spec.key)).get("stages", {})
    print(f"Dataset: {spec.name} ({spec.key})")
    for stage in ("ingest", "split", "features", "eda"):
        rec = stages.get(stage)
        if not rec:
            print(f"  {stage:<8} not run")
        else:
            extra = rec.get("status", "") or ""
            print(f"  {stage:<8} {extra or 'done':<10} {rec.get('source_kind', '')} data, updated {rec['updated_at']}")
    return 0


def cmd_app(args, settings) -> int:
    entry = settings.root / "app" / "main.py"
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(entry), *args.streamlit_args],
                           cwd=settings.root)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m cri", description="Credit Risk Intelligence")
    parser.add_argument("--version", action="version", version=f"cri {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="apply database migrations").set_defaults(func=cmd_init_db)
    p = sub.add_parser("fetch", help="download the source file")
    p.add_argument("--force", action="store_true", help="download again even if the file exists")
    p.set_defaults(func=cmd_fetch)
    p = sub.add_parser("synthetic", help="write a synthetic source file")
    p.add_argument("--rows", type=int, default=30_000)
    p.add_argument("--seed", type=int, default=20251001)
    p.set_defaults(func=cmd_synthetic)
    for name, func, help_text in (("ingest", cmd_ingest, "validate and load the source file"),
                                  ("phase1", cmd_phase1, "ingest, then split")):
        p = sub.add_parser(name, help=help_text)
        group = p.add_mutually_exclusive_group()
        group.add_argument("--path", help="source file (default: data/raw/<dataset>/<file>)")
        group.add_argument("--synthetic", action="store_true", help="use synthetic data")
        p.set_defaults(func=func)
    sub.add_parser("split", help="create the four-way split").set_defaults(func=cmd_split)
    sub.add_parser("features", help="build feature views").set_defaults(func=cmd_features)
    sub.add_parser("eda", help="Train-only segment analysis").set_defaults(func=cmd_eda)
    sub.add_parser("phase2", help="features, then eda").set_defaults(func=cmd_phase2)
    sub.add_parser("status", help="show pipeline stage status").set_defaults(func=cmd_status)
    p = sub.add_parser("app", help="start the dashboard")
    p.add_argument("streamlit_args", nargs=argparse.REMAINDER)
    p.set_defaults(func=cmd_app)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
        configure_logging(settings.logs_dir, settings.log_level)
        return args.func(args, settings)
    except CRIError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        log.error("Command failed", extra={"ctx": {"command": args.command, "error": str(exc)}})
        return 1
