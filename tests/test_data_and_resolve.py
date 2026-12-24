"""Data loading/cleaning and client resolution."""
import json

import pytest

from cia.data import DEFAULT_DATA_DIR, load_dataset
from cia.tools import resolve_client


def test_known_duplicates_are_removed_and_recorded(ds):
    assert (ds["contracts"].contract_id == "K-0010").sum() == 1
    assert (ds["support_tickets"].ticket_id == "T-0281").sum() == 1
    u = ds["usage_monthly"]
    assert len(u[(u.client_id == "C006") & (u.product_id == "LIVE_DATA") & (u.month == "2026-08")]) == 1
    details = " ".join(i.detail for i in ds.issues)
    assert "K-0010" in details and "T-0281" in details and "U-01991" in details
    assert {i.client_id for i in ds.issues} >= {"C006", "C010"}


def test_no_duplicate_natural_keys_after_cleaning(ds):
    assert not ds["usage_monthly"].duplicated(["client_id", "product_id", "month"]).any()
    for name in ["contracts", "support_tickets", "contract_lines", "crm_opportunities"]:
        df = ds[name]
        assert not df.duplicated(df.columns[0]).any(), name


def test_types_are_cast(ds):
    assert str(ds["contracts"].arr_eur.dtype) == "Int64"
    assert ds["usage_monthly"].units_used.dtype.kind == "f"
    # blank included_units become NaN, not 0
    u = ds["usage_monthly"]
    assert u[(u.client_id == "C007") & (u.month == "2026-10")].included_units.isna().all()


def test_csv_fallback_matches_sqlite(tmp_path):
    import shutil
    d = tmp_path / "csv_only"
    shutil.copytree(DEFAULT_DATA_DIR, d)
    (d / "client_intel.db").unlink()
    load_dataset.cache_clear()
    a, b = load_dataset(), load_dataset(str(d))
    for t in a.tables:
        assert len(a[t]) == len(b[t]), t
    assert a.notes_text.keys() == b.notes_text.keys()
    load_dataset.cache_clear()


def test_meeting_note_text_loaded(ds):
    assert "trialling another in-play odds supplier" in ds.notes_text["N-003"]


@pytest.mark.parametrize("query,expected", [
    ("Halden Bet", "C001"), ("Corvane Media", "C002"), ("Brenmoor League", "C003"),
    ("Oakhurst Cricket Board", "C011"), ("C009", "C009"), ("c9", "C009"), ("halden", "C001"),
    ("Brenmoor Football League", "C003"), ("Varrow Racing", "C007"), ("Marrowfield", "C005"),
    ("  pellucid odds ", "C009"),
])
def test_resolve_informal_names(ds, query, expected):
    r = resolve_client(ds, query)
    assert r["status"] == "resolved", r
    assert r["matches"][0]["client_id"] == expected


def test_every_client_resolves_to_itself_by_name_and_id(ds):
    for _, c in ds["clients"].iterrows():
        assert resolve_client(ds, c.client_name)["matches"][0]["client_id"] == c.client_id
        assert resolve_client(ds, c.client_id)["matches"][0]["client_id"] == c.client_id


def test_sample_requests_all_resolve(ds):
    reqs = json.loads((DEFAULT_DATA_DIR / "sample_requests.json").read_text())
    for q in reqs:
        assert resolve_client(ds, q["client"])["status"] == "resolved", q


@pytest.mark.parametrize("query", ["Nonexistent Holdings", "C999", "xyz"])
def test_unknown_client_not_found(ds, query):
    assert resolve_client(ds, query)["status"] == "not_found"


def test_ambiguous_query_asks_instead_of_guessing(ds):
    r = resolve_client(ds, "Sport")
    assert r["status"] == "ambiguous"
    assert len(r["matches"]) >= 2
