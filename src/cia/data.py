"""Data access layer.

Loads the starter pack from SQLite (falls back to CSV), casts types and cleans
the data *in code* (source files are never modified). Every cleaning action is
recorded as a `DataIssue` so the briefing can show it instead of hiding it.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = ROOT / "data" / "starter_pack"
AS_OF = date(2026, 11, 1)

TABLES = {
    # table name -> (primary key, natural key used to detect logical duplicates)
    "clients": ("client_id", None),
    "products": ("product_id", None),
    "contracts": ("contract_id", None),
    "contract_lines": ("line_id", None),
    "usage_monthly": ("usage_id", ["client_id", "product_id", "month"]),
    "support_tickets": ("ticket_id", None),
    "crm_opportunities": ("opp_id", None),
    "meeting_notes_index": ("note_id", None),
}

INT_COLS = {
    "contracts": ["term_months", "notice_period_days", "arr_eur"],
    "contract_lines": ["annual_fee_eur", "included_units_monthly"],
    "products": ["list_price_from_eur"],
    "crm_opportunities": ["amount_eur"],
}
FLOAT_COLS = {
    "usage_monthly": ["units_used", "included_units"],
    "contract_lines": ["overage_rate_eur_per_unit"],
    "support_tickets": ["csat_score"],
}


@dataclass
class DataIssue:
    kind: str  # duplicate_row | conflicting_duplicate | ...
    table: str
    detail: str
    row_ids: list[str]
    client_id: str | None = None


@dataclass
class Dataset:
    tables: dict[str, pd.DataFrame]
    issues: list[DataIssue] = field(default_factory=list)
    notes_text: dict[str, str] = field(default_factory=dict)
    data_dir: Path = DEFAULT_DATA_DIR

    def __getitem__(self, name: str) -> pd.DataFrame:
        return self.tables[name]

    def issues_for(self, client_id: str) -> list[DataIssue]:
        return [i for i in self.issues if i.client_id == client_id]


def _read_raw(data_dir: Path) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    db = data_dir / "client_intel.db"
    raw: dict[str, pd.DataFrame] = {}
    notes: dict[str, str] = {}
    if db.exists():
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            for t in TABLES:
                raw[t] = pd.read_sql(f"SELECT * FROM {t}", con).astype(str)
            body = pd.read_sql("SELECT * FROM meeting_notes", con)
            if "note_id" in body.columns and "body" in body.columns:
                notes = dict(zip(body["note_id"], body["body"]))
        finally:
            con.close()
    else:
        for t in TABLES:
            raw[t] = pd.read_csv(data_dir / f"{t}.csv", dtype=str, keep_default_na=False)
    if not notes:
        idx = raw["meeting_notes_index"]
        for _, r in idx.iterrows():
            p = data_dir / r["file"]
            if p.exists():
                notes[r["note_id"]] = p.read_text(encoding="utf-8")
    return raw, notes


def _clean_text(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in df.columns:
        df[c] = df[c].fillna("").astype(str).str.strip()
        df.loc[df[c].isin(["None", "nan", "NaN", "NULL"]), c] = ""
    return df


def _cast(name: str, df: pd.DataFrame) -> pd.DataFrame:
    for c in INT_COLS.get(name, []):
        df[c] = pd.to_numeric(df[c].replace("", None), errors="coerce").astype("Int64")
    for c in FLOAT_COLS.get(name, []):
        df[c] = pd.to_numeric(df[c].replace("", None), errors="coerce")
    return df


def _dedupe(name: str, df: pd.DataFrame, issues: list[DataIssue]) -> pd.DataFrame:
    pk, natural = TABLES[name]
    has_client = "client_id" in df.columns
    # 1. exact duplicate rows (same PK, same content)
    dup_mask = df.duplicated(keep="first")
    for _, r in df[dup_mask].iterrows():
        issues.append(DataIssue("duplicate_row", name,
                                f"{name} row {r[pk]} appears more than once; extra copy ignored",
                                [r[pk]], r["client_id"] if has_client else None))
    df = df[~dup_mask]
    # 2. same PK, different content -> conflict, keep first, flag
    pk_dup = df.duplicated(pk, keep=False)
    for key, g in df[pk_dup].groupby(pk):
        issues.append(DataIssue("conflicting_duplicate", name,
                                f"{name} {key} has {len(g)} versions with different values; first kept",
                                [key], g.iloc[0]["client_id"] if has_client else None))
    df = df.drop_duplicates(pk, keep="first")
    # 3. logical duplicates on the natural key (e.g. two usage rows for one month)
    if natural:
        nat_dup = df.duplicated(natural, keep=False)
        for keyvals, g in df[nat_dup].groupby(natural):
            g = g.sort_values(pk)
            ids = list(g[pk])
            value_cols = [c for c in df.columns if c not in (pk, *natural, "source")]
            same = (g[value_cols].astype(str).nunique() <= 1).all()
            kind = "duplicate_row" if same else "conflicting_duplicate"
            detail = (f"{name}: {len(g)} rows for {'/'.join(map(str, keyvals))} "
                      f"({', '.join(ids)}); {'identical values, ' if same else 'values differ, '}kept {ids[0]}")
            issues.append(DataIssue(kind, name, detail, ids, g.iloc[0].get("client_id")))
        df = df.sort_values(pk).drop_duplicates(natural, keep="first")
    return df.reset_index(drop=True)


@lru_cache(maxsize=4)
def load_dataset(data_dir: str | None = None) -> Dataset:
    d = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    raw, notes = _read_raw(d)
    issues: list[DataIssue] = []
    tables: dict[str, pd.DataFrame] = {}
    for name, df in raw.items():
        df = _clean_text(df)
        df = _dedupe(name, df, issues)
        tables[name] = _cast(name, df)
    return Dataset(tables=tables, issues=issues, notes_text=notes, data_dir=d)


def parse_date(s: str) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def month_range(start: str, end: str) -> list[str]:
    """Inclusive list of YYYY-MM strings."""
    return [str(p) for p in pd.period_range(start, end, freq="M")]


def shift_month(month: str, n: int) -> str:
    return str(pd.Period(month, freq="M") + n)
