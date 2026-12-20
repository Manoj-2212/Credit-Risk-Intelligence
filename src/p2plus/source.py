"""Reading and fetching source files.

The reader returns values exactly as delivered (no type conversion). Conversion and
validation happen in validation.py, so a problem in the file is always reported as a
finding with a count rather than silently fixed while reading.
"""

from __future__ import annotations

import csv
import hashlib
import io
import shutil
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from p2plus.errors import SourceFileError
from p2plus.logging_setup import get_logger
from p2plus.spec import DatasetSpec

log = get_logger("source")
SUPPORTED_SUFFIXES = {".xls", ".csv"}


@dataclass(frozen=True)
class SourceTable:
    frame: pd.DataFrame          # source column names, raw values (object dtype)
    path: Path
    sha256: str
    physical_rows: int           # data rows counted independently of pandas
    extra_columns: tuple[str, ...]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _count_rows_independently(path: Path, header_row: int) -> int:
    """Count data rows without pandas, as an independent reconciliation figure."""
    if path.suffix.lower() == ".xls":
        import xlrd

        book = xlrd.open_workbook(str(path), on_demand=True)
        try:
            sheet = book.sheet_by_index(0)
            rows = sheet.nrows
            # Ignore fully empty trailing rows, which Excel files sometimes carry.
            while rows > 0 and all(str(v).strip() == "" for v in sheet.row_values(rows - 1)):
                rows -= 1
        finally:
            book.release_resources()
        return rows - header_row - 1
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = sum(1 for row in csv.reader(fh) if any(cell.strip() for cell in row))
    return rows - header_row - 1


def read_source(path: Path, spec: DatasetSpec) -> SourceTable:
    if not path.is_file():
        raise SourceFileError(f"Source file not found: {path}")
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise SourceFileError(f"Unsupported file type '{suffix}'. Supported: {sorted(SUPPORTED_SUFFIXES)}")

    try:
        if suffix == ".xls":
            frame = pd.read_excel(path, sheet_name=0, header=spec.header_row, dtype=object, engine="xlrd")
        else:
            frame = pd.read_csv(
                path, header=spec.header_row, dtype=str, keep_default_na=False, encoding="utf-8-sig"
            )
            frame = frame.replace({"": None})
    except Exception as exc:  # the readers raise many unrelated exception types
        raise SourceFileError(f"Could not read {path.name}: {exc}") from exc

    frame.columns = [str(c).strip() for c in frame.columns]
    frame = frame.dropna(how="all").reset_index(drop=True)

    expected = [c.source for c in spec.columns]
    missing = [c for c in expected if c not in frame.columns]
    if missing:
        raise SourceFileError(
            f"{path.name} does not match the '{spec.key}' specification. "
            f"Missing columns: {missing}. Found: {list(frame.columns)}. "
            f"Check header_row (currently {spec.header_row}) in the dataset specification."
        )
    extra = tuple(c for c in frame.columns if c not in expected)
    physical = _count_rows_independently(path, spec.header_row)
    log.info("Read source file", extra={"ctx": {"file": path.name, "rows": len(frame), "columns": frame.shape[1]}})
    return SourceTable(frame[expected].copy(), path, sha256_of(path), physical, extra)


def fetch_source(spec: DatasetSpec, data_dir: Path, *, force: bool = False) -> Path:
    """Download the dataset archive named in the specification and extract its data file.

    The extracted file is checked against the specification's SHA-256 when one is
    recorded. Without a recorded hash the hash is printed so it can be added."""
    url = spec.meta.get("download_url")
    member = spec.meta.get("archive_member")
    if not url or not member:
        raise SourceFileError("The specification has no download_url/archive_member; place the file manually.")
    target_dir = data_dir / "raw" / spec.key
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / Path(member).name
    if target.exists() and not force:
        log.info("Source file already present", extra={"ctx": {"path": str(target)}})
        return target

    log.info("Downloading dataset archive", extra={"ctx": {"url": url}})
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "p2plus-data-fetch"})
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read()
    except Exception as exc:
        raise SourceFileError(
            f"Download failed ({exc}). Download {url} manually and extract '{member}' into {target_dir}"
        ) from exc
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = archive.namelist()
            match = next((n for n in names if Path(n).name == Path(member).name), None)
            if match is None:
                raise SourceFileError(f"'{member}' not found in the archive. Contents: {names}")
            with archive.open(match) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    except zipfile.BadZipFile as exc:
        raise SourceFileError(f"The downloaded file is not a valid zip archive: {exc}") from exc
    digest = sha256_of(target)
    if spec.source_sha256 and digest != spec.source_sha256:
        target.unlink(missing_ok=True)
        raise SourceFileError(
            f"SHA-256 mismatch for {target.name}: expected {spec.source_sha256}, got {digest}. File removed."
        )
    log.info("Source file saved", extra={"ctx": {"path": str(target), "sha256": digest}})
    return target


def default_source_path(spec: DatasetSpec, data_dir: Path) -> Path:
    member = spec.meta.get("archive_member") or f"{spec.key}.csv"
    return data_dir / "raw" / spec.key / Path(member).name
