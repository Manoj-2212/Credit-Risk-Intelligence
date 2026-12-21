"""Dataset onboarding: read an uploaded CSV or Excel file, describe it, suggest a mapping,
validate the mapping and turn the file into a typed table ready for PostgreSQL.

Everything here is pure (no database), so each step is unit-tested on its own. The
mapping is always the user's decision; suggestions only pre-fill the form. Nothing is
invented: a field the file does not contain stays unmapped, and the analyses that
need it say so.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from cri.validation import Finding

MAX_BYTES = 200 * 1024 * 1024
MAX_ROWS = 2_000_000
MIN_ROWS = 200
MIN_EACH_CLASS = 20
MAX_CATEGORY_LEVELS = 60

ROLES = ("numeric", "category", "identifier", "outcome", "date", "sensitive", "exclude")
ROLE_LABELS = {
    "numeric": "Risk factor (number)",
    "category": "Risk factor (category)",
    "identifier": "Customer or loan ID",
    "outcome": "Outcome (default)",
    "date": "Date",
    "sensitive": "Sensitive (audit only)",
    "exclude": "Do not use",
}
BUSINESS_FIELDS = {
    "exposure": "Loan amount or credit limit",
    "balance": "Outstanding balance",
    "income": "Income",
    "date": "Date of loan or observation",
    "age": "Customer age",
}

_SENSITIVE = re.compile(r"(^|_)(sex|gender|race|ethnic\w*|religion|nationality|national_origin|age)($|_)")
_OUTCOME = re.compile(r"(default|target|loan_status|^bad$|bad_flag|delinq|seriousdlq|charged|^y$|label|^class$|"
                      r"outcome|credit_risk|risk_flag|^risk$|good_bad|bad_good)")
# A column called just "status" is an outcome only when its values say so (in German Credit it is
# the checking-account status, a risk factor).
_WEAK_OUTCOME = re.compile(r"^(loan_)?status$")
_EXACT_OUTCOME = re.compile(r"^(target|default|defaulted|loan_status|bad|y|class|label|outcome|credit_risk|"
                            r"default_payment_next_month|default_payment|is_default|seriousdlqin2yrs)$")
# Past defaults ("default on file", "previous default") are risk factors, not the outcome.
_PAST = re.compile(r"(on_file|history|hist|prev|previous|past|ever|prior|num_|count|_cnt)")
_ID = re.compile(r"(^id$|_id$|^id_|customer_?id|client_?id|loan_?id|member_?id|account_?(no|number|id))")
_DATE = re.compile(r"(date|_dt$|^dt_|issue_d|month|period|year)")
_EXPOSURE = re.compile(r"(loan_?amn?t|loan_?amount|credit_?limit|limit_?bal|amount_?borrowed|principal|funded_amnt|"
                       r"^amount$|credit_?amount|amt_credit)")
_BALANCE = re.compile(r"(outstanding|balance|out_prncp|revol_bal|debt)")
_INCOME = re.compile(r"(income|salary|annual_inc|earnings)")
# Fields that are usually recorded after the outcome is known; using them leaks the answer.
_POST_OUTCOME = re.compile(r"(recover|collection|settlement|last_pymnt|total_pymnt|total_rec|out_prncp|"
                           r"chargeoff|charge_off|write_?off|hardship|debt_settlement)")

POSITIVE_WORDS = ("default", "charged off", "charged_off", "chargeoff", "bad", "delinquent", "late", "written off",
                  "write off", "yes", "true", "1")
NEGATIVE_WORDS = ("fully paid", "paid", "good", "no", "false", "0", "non-default", "non default", "repaid")
UNKNOWN_WORDS = ("current", "in grace", "issued", "pending", "ongoing", "open")


@dataclass(frozen=True)
class FileInfo:
    name: str
    size_bytes: int
    sha256: str
    kind: str                      # csv | excel
    sheet: str | None = None
    sheets: tuple[str, ...] = ()
    encoding: str | None = None
    delimiter: str | None = None
    rows: int = 0
    columns: int = 0
    header_row: int | None = 1       # 1-based row holding the column names; None = no header
    header_note: str = ""


class UploadError(ValueError):
    """The file cannot be read; the message is shown to the user as it is."""


def _clean_columns(cols) -> list[str]:
    out, seen = [], {}
    for i, c in enumerate(cols):
        name = str(c).strip() if c is not None and str(c).strip() and not str(c).startswith("Unnamed:") \
            else f"column_{i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


def _is_number(v) -> bool:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return False
    try:
        float(str(v).strip().replace(",", ""))
        return True
    except ValueError:
        return False


def _numeric_share(s: pd.Series) -> float:
    vals = s.dropna()
    return float(vals.map(_is_number).mean()) if len(vals) else 0.0


def _header_is_data(frame: pd.DataFrame) -> bool:
    """A header cell that is itself a number, over a numeric column, means the file has no header row."""
    hits = 0
    for col in frame.columns:
        if _is_number(col) and _numeric_share(frame[col].head(200)) > 0.9:
            hits += 1
    return hits >= 1


def _first_row_is_header(frame: pd.DataFrame) -> bool:
    """True when row 0 is all text but most columns below it are numbers (a second header row)."""
    if len(frame) < 3:
        return False
    first = frame.iloc[0]
    if first.isna().any() or any(_is_number(v) for v in first):
        return False
    numeric_below = sum(_numeric_share(frame[c].iloc[1:201]) > 0.9 for c in frame.columns)
    return numeric_below >= max(2, frame.shape[1] // 2)


def _decode(data: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise UploadError("The file's text encoding could not be detected.")


def _sniff_delimiter(text: str, lower: str) -> str:
    sample = text[:65536]
    try:
        found = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        found = None
    lines = [ln for ln in sample.splitlines()[:50] if ln.strip()]
    if found is None:
        if lower.endswith(".tsv"):
            return "\t"
        if lines and not any(d in lines[0] for d in ",;\t|") and len(lines[0].split()) > 1:
            return "whitespace"
        return ","
    # a sniffed delimiter that never splits a line is not the delimiter
    if lines and all(found not in ln for ln in lines) and len(lines[0].split()) > 1:
        return "whitespace"
    return found


TEXT_EXTENSIONS = (".csv", ".txt", ".tsv", ".data", ".dat")
EXCEL_EXTENSIONS = (".xlsx", ".xlsm", ".xls")
HEADER_CHOICES = ("auto", "first", "second", "none")
DELIMITER_CHOICES = {"auto": None, "comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|", "space": "whitespace"}


def read_upload(data: bytes, filename: str, sheet: str | None = None, *, header: str = "auto",
                delimiter: str = "auto") -> tuple[pd.DataFrame, FileInfo]:
    """Read CSV-like text (.csv .txt .tsv .data .dat) or Excel (.xlsx with openpyxl, .xls with xlrd).

    header: auto (detected), first (row 1 holds the names), second (row 2 holds the names,
    row 1 is ignored) or none (no names in the file; columns are numbered).
    delimiter: auto or one of DELIMITER_CHOICES (text files only).
    """
    if not data:
        raise UploadError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise UploadError(f"The file is {len(data) / 1e6:,.0f} MB; the limit is {MAX_BYTES / 1e6:,.0f} MB.")
    if header not in HEADER_CHOICES:
        raise UploadError(f"Unknown header option '{header}'.")
    if delimiter not in DELIMITER_CHOICES:
        raise UploadError(f"Unknown delimiter option '{delimiter}'.")
    digest = hashlib.sha256(data).hexdigest()
    lower = filename.lower()
    if lower.endswith(EXCEL_EXTENSIONS):
        engine = "xlrd" if lower.endswith(".xls") else "openpyxl"
        try:
            book = pd.ExcelFile(io.BytesIO(data), engine=engine)
        except Exception as exc:
            raise UploadError(f"This Excel file could not be opened ({type(exc).__name__}: {exc}).") from exc
        sheets = tuple(str(s) for s in book.sheet_names)
        chosen = sheet if sheet in sheets else sheets[0]

        def reader(hdr):
            return pd.read_excel(book, sheet_name=chosen, header=hdr)
        base = dict(kind="excel", sheet=chosen, sheets=sheets)
    elif lower.endswith(TEXT_EXTENSIONS):
        text, encoding = _decode(data)
        sep = DELIMITER_CHOICES[delimiter] or _sniff_delimiter(text, lower)

        def reader(hdr):
            try:
                if sep == "whitespace":
                    return pd.read_csv(io.StringIO(text), sep=r"\s+", header=hdr, engine="python")
                return pd.read_csv(io.StringIO(text), sep=sep, header=hdr, low_memory=False)
            except Exception as exc:
                raise UploadError(f"The file could not be parsed ({type(exc).__name__}: {exc}).") from exc
        base = dict(kind="csv", encoding=encoding, delimiter="space" if sep == "whitespace" else sep)
    else:
        raise UploadError("Supported files: CSV or text (.csv, .txt, .tsv, .data, .dat) and Excel (.xlsx, .xls).")

    header_note = ""
    if header == "none":
        frame = reader(None)
        header_row = None
    elif header == "second":
        frame = reader(1)
        header_row = 2
    else:
        frame = reader(0)
        header_row = 1
        if header == "auto" and frame.shape[1] >= 2:
            if _header_is_data(frame):
                frame, header_row = reader(None), None
                header_note = "The first row looks like data, so the file was read without column names."
            elif _first_row_is_header(frame):
                frame, header_row = reader(1), 2
                header_note = "Row 2 holds the column names (row 1 was a second header line and is ignored)."
    if header_row is None:
        frame.columns = [f"column_{i + 1}" for i in range(frame.shape[1])]
    frame.columns = _clean_columns(frame.columns)
    frame = frame.dropna(how="all")
    if frame.empty or frame.shape[1] < 2:
        raise UploadError("The file has no data rows or fewer than two columns. "
                          "If the values are separated by spaces, choose 'Space' as the separator.")
    if len(frame) > MAX_ROWS:
        raise UploadError(f"The file has {len(frame):,} rows; the limit is {MAX_ROWS:,}.")
    frame = frame.reset_index(drop=True)
    info = FileInfo(filename, len(data), digest, rows=len(frame), columns=frame.shape[1], header_row=header_row,
                    header_note=header_note, **base)
    return frame, info


# --------------------------------------------------------------------------------
# describing the columns

def snake(name: str) -> str:
    s = re.sub(r"[^0-9a-zA-Z]+", "_", str(name)).strip("_").lower()
    s = re.sub(r"_+", "_", s) or "column"
    return s if s[0].isalpha() else "c_" + s


def _numeric_view(s: pd.Series) -> tuple[pd.Series, float]:
    if pd.api.types.is_bool_dtype(s):
        return s.astype(float), 1.0
    if pd.api.types.is_numeric_dtype(s):
        return s.astype(float), 1.0
    cleaned = s.astype(str).str.replace(r"[,\s%$€£₹]", "", regex=True).replace({"": np.nan, "nan": np.nan})
    num = pd.to_numeric(cleaned, errors="coerce")
    present = s.notna().sum()
    return num, (float(num.notna().sum() / present) if present else 0.0)


def _date_view(s: pd.Series) -> tuple[pd.Series, float]:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s, 1.0
    if pd.api.types.is_numeric_dtype(s):
        return pd.Series(pd.NaT, index=s.index), 0.0
    present = s.notna().sum()
    if not present:
        return pd.Series(pd.NaT, index=s.index), 0.0
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%b-%Y", "%Y-%m", "%d-%m-%Y", "%Y%m%d"):
        parsed = pd.to_datetime(s, format=fmt, errors="coerce")
        if parsed.notna().sum() / present >= 0.95:
            return parsed, float(parsed.notna().sum() / present)
    parsed = pd.to_datetime(s, errors="coerce", format="mixed")
    return parsed, float(parsed.notna().sum() / present)


def infer_type(s: pd.Series) -> str:
    """numeric | category | date | identifier | text | empty"""
    n = len(s)
    present = s.dropna()
    if present.empty:
        return "empty"
    distinct = present.nunique()
    num, share = _numeric_view(s)
    if share >= 0.95:
        if distinct <= 2:
            return "category" if not pd.api.types.is_numeric_dtype(s) else "numeric"
        integer_like = bool(np.all(np.mod(num.dropna(), 1) == 0))
        if integer_like and distinct == n and n > 50 and num.dropna().is_monotonic_increasing:
            return "identifier"
        return "numeric"
    _, dshare = _date_view(s)
    if dshare >= 0.95:
        return "date"
    if distinct == len(present) and n > 50:
        return "identifier"
    if distinct <= MAX_CATEGORY_LEVELS:
        return "category"
    return "text"


def profile_columns(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for col in frame.columns:
        s = frame[col]
        kind = infer_type(s)
        num, nshare = _numeric_view(s)
        info = {"column": col, "detected": kind, "dtype": str(s.dtype), "missing": int(s.isna().sum()),
                "missing_share": float(s.isna().mean()), "distinct": int(s.nunique(dropna=True)),
                "examples": ", ".join(str(v) for v in pd.unique(s.dropna())[:4]),
                "min": None, "median": None, "max": None, "unusual": 0, "unusual_note": ""}
        if kind == "numeric" and num.notna().any():
            v = num.dropna()
            q1, q3 = v.quantile([0.25, 0.75])
            iqr = q3 - q1
            lo, hi = q1 - 3 * iqr, q3 + 3 * iqr
            extreme = int(((v < lo) | (v > hi)).sum()) if iqr > 0 else 0
            bad = int((s.notna() & num.isna()).sum())
            info.update(min=float(v.min()), median=float(v.median()), max=float(v.max()), unusual=extreme + bad,
                        unusual_note="; ".join(x for x in (
                            f"{extreme:,} far outside the usual range" if extreme else "",
                            f"{bad:,} values that are not numbers" if bad else "") if x))
        rows.append(info)
    return pd.DataFrame(rows)


def duplicate_rows(frame: pd.DataFrame) -> int:
    return int(frame.duplicated().sum())


# --------------------------------------------------------------------------------
# suggestions

def suggest_mapping(frame: pd.DataFrame, profile: pd.DataFrame) -> dict:
    """A starting point for the mapping form. Every value is editable by the user."""
    roles: dict[str, str] = {}
    business: dict[str, str | None] = {k: None for k in BUSINESS_FIELDS}
    detected = dict(zip(profile["column"], profile["detected"]))
    outcome = _pick_outcome(frame)
    for col in frame.columns:
        key = snake(col)
        kind = detected[col]
        if col == outcome:
            roles[col] = "outcome"
            continue
        if _ID.search(key) and kind in ("identifier", "numeric", "text"):
            roles[col] = "identifier"
        elif _SENSITIVE.search(key):
            roles[col] = "sensitive"
        elif _POST_OUTCOME.search(key):
            roles[col] = "exclude"
        elif kind == "date":
            roles[col] = "date"
        elif kind == "numeric":
            roles[col] = "numeric"
        elif kind == "category":
            roles[col] = "category"
        else:
            roles[col] = "exclude"
        for fld, pattern in (("exposure", _EXPOSURE), ("balance", _BALANCE), ("income", _INCOME)):
            if business[fld] is None and kind == "numeric" and pattern.search(key):
                business[fld] = col
        if business["date"] is None and roles[col] == "date":
            business["date"] = col
        if business["age"] is None and re.search(r"(^|_)age($|_)", key) and kind == "numeric":
            business["age"] = col
    if outcome is None:  # fall back to a two-valued column at the end of the file
        for col in reversed(list(frame.columns)):
            if frame[col].nunique(dropna=True) == 2:
                outcome = col
                roles[col] = "outcome"
                break
    positive, negative = suggest_outcome_values(frame[outcome]) if outcome else ([], [])
    return {"roles": roles, "business": business, "outcome": outcome, "positive": positive, "negative": negative}


def _outcome_words(s: pd.Series) -> bool:
    words = POSITIVE_WORDS[:9] + NEGATIVE_WORDS[:2] + ("non-default",)
    return any(any(w in str(v).lower() for w in words) for v in s.dropna().unique()[:20])


def _pick_outcome(frame: pd.DataFrame) -> str | None:
    """The most outcome-like column: a strong name beats a weak one, two values beat several,
    and a later column wins a tie (outcomes are usually last)."""
    best, best_score = None, 0
    for pos, col in enumerate(frame.columns):
        key = snake(col)
        levels = frame[col].nunique(dropna=True)
        if levels < 1 or levels > 12:
            continue
        score = 0
        if _EXACT_OUTCOME.search(key):
            score = 4
        elif _OUTCOME.search(key) and not _PAST.search(key):
            score = 3
        elif _OUTCOME.search(key):
            score = 1
        elif _WEAK_OUTCOME.search(key) and _outcome_words(frame[col]):
            score = 2
        if score == 0:
            continue
        score += 1 if levels == 2 else 0
        if score >= best_score:          # a later column wins a tie
            best, best_score = col, score
    return best


def outcome_values(s: pd.Series) -> list[str]:
    return [str(v) for v in pd.Series(s.dropna().unique()).sort_values(key=lambda x: x.astype(str))]


def _norm_value(v) -> str:
    """Canonical text for an outcome value: 1.0 and '1' and 1 are the same value."""
    if isinstance(v, (bool, np.bool_)):
        return str(bool(v))
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)) and float(v).is_integer():
        return str(int(v))
    return str(v).strip()


def suggest_outcome_values(s: pd.Series) -> tuple[list[str], list[str]]:
    normed = s.dropna().map(_norm_value)
    values = sorted(set(normed))
    if set(values) in ({"0", "1"}, {"False", "True"}):
        # Convention: 1 / True marks the event. The mapping screen shows the resulting default
        # share, and validation warns when more than half the rows would be defaults.
        return [values[1]], [values[0]]
    if len(values) == 2 and all(_is_number(v) for v in values):
        # Other bare codes (1/2 and similar) do not say which is default. Defaults are the
        # minority in almost every credit portfolio, so the rarer code is suggested; on a tie
        # the higher code. The user confirms it on the mapping screen, with the counts shown.
        counts = normed.value_counts()
        a, b = values
        rare = a if counts[a] < counts[b] else b
        return [rare], [a if rare == b else b]
    positive, negative = [], []
    for v in values:
        low = v.lower()
        if any(w in low for w in UNKNOWN_WORDS):
            continue
        if low in ("1", "true", "yes", "y") or any(w in low for w in POSITIVE_WORDS[:9]):
            positive.append(v)
        elif low in ("0", "false", "no", "n") or any(w in low for w in NEGATIVE_WORDS[:6]):
            negative.append(v)
    if not positive and not negative and len(values) == 2:
        negative, positive = [values[0]], [values[1]]
    return positive, negative


def post_outcome_suspects(columns) -> list[str]:
    return [c for c in columns if _POST_OUTCOME.search(snake(c))]


# --------------------------------------------------------------------------------
# the saved configuration

@dataclass
class MappingChoice:
    name: str                                  # dataset display name
    key: str
    roles: dict[str, str]                      # source column -> role
    outcome: str
    positive: list[str]
    negative: list[str]
    business: dict[str, str | None] = field(default_factory=dict)
    entity_label: str = "loan"
    outcome_label: str = "default"
    currency: str = ""
    description: str = ""


def build_config(choice: MappingChoice, info: FileInfo) -> dict:
    used: set[str] = {"entity_id", "target", "source_id"}
    columns = []
    for source, role in choice.roles.items():
        if role in ("exclude", "outcome", "identifier"):
            continue
        name = snake(source)
        while name in used:
            name += "_x"
        used.add(name)
        columns.append({"source": source, "name": name, "role": role, "label": str(source).replace("_", " ")})
    ident = next((c for c, r in choice.roles.items() if r == "identifier"), None)
    by_source = {c["source"]: c["name"] for c in columns}
    business = {k: by_source.get(v) for k, v in (choice.business or {}).items() if v}
    return {
        "version": 1,
        "key": choice.key, "name": choice.name, "description": choice.description,
        "source_file": info.name, "source_sha256": info.sha256, "sheet": info.sheet,
        "entity_label": choice.entity_label, "currency": choice.currency,
        "outcome": {"column": choice.outcome, "positive": list(choice.positive), "negative": list(choice.negative),
                    "label": choice.outcome_label},
        "identifier": ident,
        "columns": columns,
        "business": business,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


LEAK_BLOCK_AUC = 0.98
LEAK_WARN_AUC = 0.90


def single_factor_auc(x: pd.Series, y: pd.Series, numeric: bool) -> float | None:
    """How well one column alone separates defaults from non-defaults (0.5 = not at all,
    1.0 = perfectly, either direction). Used to catch a column that is the outcome in disguise."""
    ok = y.notna()
    x, y = x[ok], y[ok].astype(int)
    if y.nunique() < 2 or len(y) < 20:
        return None
    if numeric:
        score, _ = _numeric_view(x)
        score = score.fillna(score.median() if score.notna().any() else 0.0)
    else:
        key = x.astype("string").fillna("(blank)")
        score = y.groupby(key).transform("mean")
    ranks = score.rank().to_numpy()
    pos = y.to_numpy() == 1
    n1, n0 = pos.sum(), (~pos).sum()
    auc = (ranks[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)
    return float(max(auc, 1 - auc))


def validate_mapping(frame: pd.DataFrame, choice: MappingChoice) -> list[Finding]:
    """Errors block saving; warnings are shown and recorded."""
    out: list[Finding] = []
    n = len(frame)

    def add(check, title, severity, column=None, rows=0, detail="", treatment="", reason=""):
        out.append(Finding(check, title, severity, column, int(rows), rows / n if n else 0.0, detail, treatment,
                           reason))

    if choice.outcome not in frame.columns:
        add("map.outcome", "No outcome column selected", "error",
            reason="Default rates, risk factors and models all need to know which customers defaulted.")
        return out
    values = frame[choice.outcome].map(lambda v: _norm_value(v) if pd.notna(v) else None)
    pos, neg = set(choice.positive), set(choice.negative)
    if pos & neg:
        add("map.outcome_overlap", "A value is marked as both default and non-default", "error", choice.outcome,
            detail=", ".join(sorted(pos & neg)))
    n_pos = int(values.isin(pos).sum())
    n_neg = int(values.isin(neg).sum())
    n_unknown = n - n_pos - n_neg
    if not pos:
        add("map.no_positive", "No outcome value is marked as default", "error", choice.outcome)
    if not neg:
        add("map.no_negative", "No outcome value is marked as non-default", "error", choice.outcome)
    if pos and neg:
        add("map.outcome_counts", "Outcome values mapped", "pass", choice.outcome, n_pos + n_neg,
            detail=f"{n_pos:,} default, {n_neg:,} non-default, {n_unknown:,} outcome not known")
    if pos and neg and n_pos > n_neg:
        add("map.outcome_reversed", "More than half the rows are marked as default", "warning", choice.outcome,
            n_pos, detail=f"{n_pos / max(n_pos + n_neg, 1):.0%} of rows with a known outcome would be defaults",
            treatment="Check the default and non-default values are not the wrong way round",
            reason="Defaults are a minority in almost every lending portfolio")
    if n_unknown:
        add("map.outcome_unknown", "Rows with no known outcome", "warning", choice.outcome, n_unknown,
            detail=f"{n_unknown:,} rows are neither default nor non-default (or are blank)",
            treatment="Kept and scored, but left out of default rates and model training",
            reason="Their outcome is not known yet; counting them either way would invent a result")
    if pos and neg and (n_pos < MIN_EACH_CLASS or n_neg < MIN_EACH_CLASS):
        add("map.too_few", "Too few defaults or non-defaults", "error", choice.outcome,
            detail=f"At least {MIN_EACH_CLASS} of each are needed; found {n_pos} and {n_neg}")
    if n_pos + n_neg < MIN_ROWS:
        add("map.too_small", "Too few rows with a known outcome", "error", rows=n_pos + n_neg,
            detail=f"At least {MIN_ROWS} are needed to split the data fairly; found {n_pos + n_neg}")
    elif n_pos + n_neg < 2000:
        add("map.small", "Small dataset", "warning", rows=n_pos + n_neg,
            detail="Results will have wide uncertainty ranges; the held-back partitions are small")
    factors = [c for c, r in choice.roles.items() if r in ("numeric", "category")]
    if not factors:
        add("map.no_factors", "No risk factors selected", "error",
            reason="Mark at least one column as a numeric or category risk factor.")
    ids = [c for c, r in choice.roles.items() if r == "identifier"]
    if len(ids) > 1:
        add("map.ids", "More than one ID column", "error", detail=", ".join(ids))
    elif ids:
        dup = int(frame[ids[0]].duplicated(keep=False).sum())
        miss = int(frame[ids[0]].isna().sum())
        if dup or miss:
            add("map.id_unique", "ID column is not unique", "warning", ids[0], dup + miss,
                detail=f"{dup:,} duplicated and {miss:,} blank IDs",
                treatment="Rows are numbered in file order; the ID is kept for reference only")
        else:
            add("map.id_unique", "ID column is unique", "pass", ids[0])
    for col in factors:
        s = frame[col]
        if s.isna().all():
            add("map.empty", "Risk factor is empty", "error", col, n)
            continue
        if choice.roles[col] == "numeric":
            num, share = _numeric_view(s)
            if share < 0.95:
                add("map.not_numeric", "Column marked as a number has text values", "error", col,
                    int((s.notna() & num.isna()).sum()), detail=f"Only {share:.0%} of values are numbers",
                    treatment="Mark it as a category or exclude it")
            elif share < 1:
                add("map.some_text", "Some values are not numbers", "warning", col,
                    int((s.notna() & num.isna()).sum()), treatment="Treated as missing")
        else:
            levels = s.nunique(dropna=True)
            if levels > MAX_CATEGORY_LEVELS:
                add("map.levels", "Category has too many distinct values", "warning", col, 0,
                    detail=f"{levels:,} values", treatment="Rare values are grouped into 'Other' when modelling")
        miss = int(s.isna().sum())
        if miss / n > 0.5:
            add("map.missing", "Mostly missing", "warning", col, miss,
                treatment="Kept; missing is treated as its own value")
    if pos and neg:
        y = values.map(lambda v: 1 if v in pos else (0 if v in neg else None))
        for col in factors:
            if frame[col].isna().all():
                continue
            auc = single_factor_auc(frame[col], y, choice.roles[col] == "numeric")
            if auc is None:
                continue
            if auc >= LEAK_BLOCK_AUC:
                add("map.leak_auc", "This column gives away the outcome", "error", col,
                    detail=f"On its own it separates defaults from non-defaults almost perfectly (AUC {auc:.3f})",
                    treatment="Exclude it, or mark it as the outcome if it is the outcome",
                    reason="A real risk factor never predicts default this well; this is usually the outcome "
                           "under another name or a value recorded after the outcome")
            elif auc >= LEAK_WARN_AUC:
                add("map.leak_auc", "Suspiciously strong risk factor", "warning", col,
                    detail=f"On its own it separates defaults from non-defaults very well (AUC {auc:.3f})",
                    treatment="Check it was known before the lending decision",
                    reason="Very strong single factors are often recorded after the outcome")
    for col in post_outcome_suspects(factors):
        add("map.leakage", "May be recorded after the outcome", "warning", col,
            detail="The name suggests a value known only after default or repayment",
            treatment="Exclude it unless you are sure it was known when the risk was assessed",
            reason="Using after-the-fact information makes models look far better than they are")
    sens_factors = [c for c in factors if _SENSITIVE.search(snake(c))]
    for col in sens_factors:
        add("map.sensitive", "Possibly sensitive attribute used as a risk factor", "warning", col,
            treatment="Consider marking it 'Sensitive (audit only)'",
            reason="Attributes such as age or sex may not be lawful lending criteria")
    date_col = (choice.business or {}).get("date")
    if date_col:
        parsed, share = _date_view(frame[date_col])
        if share < 0.9:
            add("map.date", "Date column could not be read as dates", "error", date_col,
                detail=f"Only {share:.0%} of values are dates")
    dups = duplicate_rows(frame)
    if dups:
        add("data.duplicates", "Identical rows", "warning", rows=dups, treatment="Kept as delivered",
            reason="They may be distinct customers with identical values; nothing is dropped silently")
    return out


def materialise(frame: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Typed table for PostgreSQL: entity_id (file order), source_id, target (1/0/NULL), columns."""
    out = pd.DataFrame({"entity_id": np.arange(1, len(frame) + 1, dtype="int64")})
    ident = config.get("identifier")
    out["source_id"] = frame[ident].astype(str).where(frame[ident].notna(), None).to_numpy() if ident else None
    values = frame[config["outcome"]["column"]].map(lambda v: _norm_value(v) if pd.notna(v) else None)
    target = pd.Series(pd.NA, index=frame.index, dtype="Int8")
    target[values.isin(config["outcome"]["negative"])] = 0
    target[values.isin(config["outcome"]["positive"])] = 1
    out["target"] = pd.Series([None if pd.isna(v) else int(v) for v in target], dtype=object).to_numpy()
    for c in config["columns"]:
        s = frame[c["source"]]
        if c["role"] == "numeric" or (c["role"] in ("sensitive",) and _numeric_view(s)[1] >= 0.95):
            out[c["name"]] = _numeric_view(s)[0].to_numpy()
            c["type"] = "numeric"
        elif c["role"] == "date":
            out[c["name"]] = _date_view(s)[0].dt.date.to_numpy()
            c["type"] = "date"
        else:
            out[c["name"]] = s.map(lambda v: _norm_value(v) if pd.notna(v) else None).to_numpy()
            c["type"] = "text"
    return out
