from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from cia.data import DEFAULT_DATA_DIR, load_dataset
from cia.planner import load_config, load_triggers
from cia.tools import ToolContext

AS_OF = date(2026, 11, 1)


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def triggers():
    return load_triggers()


@pytest.fixture(scope="session")
def ds():
    return load_dataset()


@pytest.fixture(scope="session")
def raw():
    """Raw CSVs, untouched, for writing independent oracle calculations in tests."""
    return {n: pd.read_csv(DEFAULT_DATA_DIR / f"{n}.csv", dtype=str, keep_default_na=False)
            for n in ["clients", "products", "contracts", "contract_lines", "usage_monthly",
                      "support_tickets", "crm_opportunities", "meeting_notes_index"]}


@pytest.fixture
def ctx(ds, cfg):
    def make(cid: str, dataset=None):
        return ToolContext(dataset or ds, cid, AS_OF, cfg)
    return make


@pytest.fixture
def mini_data(tmp_path):
    """Build a small synthetic CSV dataset (no SQLite) with known edge cases.

    Returns a function: mini_data(mutator) -> data dir path. The mutator receives a
    dict of row lists and can edit them before they are written.
    """
    def build(mutate=None) -> str:
        d = tmp_path / f"mini{len(list(tmp_path.iterdir()))}"
        d.mkdir()
        months = [str(p) for p in pd.period_range("2024-11", "2026-10", freq="M")]
        rows = {
            "clients": [{"client_id": "C900", "client_name": "Testco Sport", "segment": "Sportsbook",
                         "country": "GB", "account_owner": "Rep A", "customer_since": "2023-01-01",
                         "tier": "Core"},
                        {"client_id": "C901", "client_name": "Peerbook", "segment": "Sportsbook",
                         "country": "GB", "account_owner": "Rep B", "customer_since": "2022-01-01",
                         "tier": "Core"}],
            "products": [
                {"product_id": "LIVE_DATA", "product_name": "Live Match Data Feed", "category": "Data feeds",
                 "usage_unit": "API calls (thousands)", "list_price_from_eur": "60000",
                 "typical_segments": "Sportsbook", "description": "Real-time data.", "often_bought_with": "ODDS_LIVE"},
                {"product_id": "ODDS_LIVE", "product_name": "In-play Odds Feed", "category": "Odds",
                 "usage_unit": "markets priced (thousands)", "list_price_from_eur": "75000",
                 "typical_segments": "Sportsbook", "description": "Live prices. Requires the Live Match Data Feed.",
                 "often_bought_with": "LIVE_DATA"},
                {"product_id": "STREAM", "product_name": "Live Streaming", "category": "Streaming",
                 "usage_unit": "streamed hours", "list_price_from_eur": "55000",
                 "typical_segments": "Broadcaster", "description": "Streams.", "often_bought_with": ""}],
            "contracts": [
                {"contract_id": "K-9000", "client_id": "C900", "contract_type": "renewal", "start_date": "2024-01-01",
                 "end_date": "2025-12-31", "term_months": "24", "auto_renew": "N", "notice_period_days": "90",
                 "arr_eur": "100000", "currency": "EUR", "status": "expired", "signed_date": "2023-12-01"},
                {"contract_id": "K-9001", "client_id": "C900", "contract_type": "renewal", "start_date": "2026-01-01",
                 "end_date": "2027-03-31", "term_months": "15", "auto_renew": "Y", "notice_period_days": "60",
                 "arr_eur": "110000", "currency": "EUR", "status": "active", "signed_date": "2025-12-10"},
                {"contract_id": "K-9002", "client_id": "C901", "contract_type": "renewal", "start_date": "2025-01-01",
                 "end_date": "2027-12-31", "term_months": "36", "auto_renew": "Y", "notice_period_days": "60",
                 "arr_eur": "135000", "currency": "EUR", "status": "active", "signed_date": "2024-12-01"}],
            "contract_lines": [
                {"line_id": "L-1", "contract_id": "K-9000", "product_id": "LIVE_DATA", "annual_fee_eur": "100000",
                 "included_units_monthly": "1000", "overage_rate_eur_per_unit": "2.0"},
                {"line_id": "L-2", "contract_id": "K-9001", "product_id": "LIVE_DATA", "annual_fee_eur": "110000",
                 "included_units_monthly": "1000", "overage_rate_eur_per_unit": "2.0"},
                {"line_id": "L-3", "contract_id": "K-9002", "product_id": "LIVE_DATA", "annual_fee_eur": "60000",
                 "included_units_monthly": "1000", "overage_rate_eur_per_unit": "2.0"},
                {"line_id": "L-4", "contract_id": "K-9002", "product_id": "ODDS_LIVE", "annual_fee_eur": "75000",
                 "included_units_monthly": "100", "overage_rate_eur_per_unit": "5.0"}],
            "usage_monthly": [{"usage_id": f"U-{i:05d}", "client_id": "C900", "product_id": "LIVE_DATA",
                               "month": m, "units_used": "1000", "included_units": "1000", "source": "metering"}
                              for i, m in enumerate(months, 1)],
            "support_tickets": [
                {"ticket_id": "T-1", "client_id": "C900", "product_id": "LIVE_DATA", "opened_date": "2026-09-01",
                 "closed_date": "", "status": "open", "priority": "P1", "category": "Outage",
                 "subject": "Feed down", "csat_score": ""}],
            "crm_opportunities": [],
            "meeting_notes_index": [{"note_id": "N-900", "client_id": "C900", "meeting_date": "2026-10-01",
                                     "author": "Rep A", "title": "Check-in", "file": "meeting_notes/N-900.md"}],
        }
        note = "# Check-in\n\n- They say live data usage is up a lot this season.\n- They might cut budget.\n"
        if mutate:
            note = mutate(rows) or note
        for name, rs in rows.items():
            cols = list(rs[0].keys()) if rs else {
                "crm_opportunities": ["opp_id", "client_id", "opp_type", "product_id", "stage", "amount_eur",
                                      "created_date", "expected_close_date", "owner", "next_step"]}[name]
            with open(d / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                w.writerows(rs)
        (d / "meeting_notes").mkdir()
        (d / "meeting_notes" / "N-900.md").write_text(note, encoding="utf-8")
        load_dataset.cache_clear()
        return str(d)
    yield build
    load_dataset.cache_clear()


@pytest.fixture
def out_dir(tmp_path):
    p = tmp_path / "out"
    p.mkdir()
    return p



@pytest.fixture(autouse=True, scope="session")
def _live_keys_from_dotenv():
    """Let `pytest -m live` pick up a key from .env like the CLI does."""
    from cia.cli import load_dotenv
    load_dotenv()
