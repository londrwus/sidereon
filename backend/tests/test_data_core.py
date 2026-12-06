"""Data layer: methodology, CSV detection, sqlite repositories, ticker mapping (no network)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.db import AccountRow, Database, HoldingRow
from app.providers.markets.base import (
    adjust_probability,
    clean_mid,
    confidence,
    pick_category,
)
from app.providers.portfolio.base import SourceError
from app.providers.portfolio.csv_import import _num, parse_csv
from app.providers.portfolio.trading212 import t212_to_yahoo


# ------------------------------------------------------------------ methodology
@pytest.fixture
def handset_calibration():
    """The hand-set horizon table (the fallback when model_pack.json has no fitted `calibration` section)."""
    from app.services import quant

    quant.set_pack({})
    yield
    quant.clear_pack_override()


def test_adjust_probability_is_identity_near_resolution_and_spreads_out_far(handset_calibration):
    assert adjust_probability(0.3, 3) == pytest.approx(0.3)
    far_low, far_high = adjust_probability(0.1, 365), adjust_probability(0.9, 365)
    assert far_low < 0.1 and far_high > 0.9
    assert adjust_probability(0.5, 365) == pytest.approx(0.5)
    assert adjust_probability(0.2, 60) < adjust_probability(0.2, 20) < 0.2
    assert adjust_probability(0.1, 60, "politics") < adjust_probability(0.1, 60, "crypto")


def test_confidence_bounds_and_ordering():
    deep = confidence(5_000_000, 0.01, 5)
    thin = confidence(500, 0.15, 400)
    assert 0.0 <= thin < deep <= 1.0
    assert confidence(0, None, None) == 0.0


def test_clean_mid_falls_back_to_last_trade_on_wide_book():
    assert clean_mid(0.40, 0.42, 0.5) == (pytest.approx(0.41), pytest.approx(0.02))
    p, spread = clean_mid(0.10, 0.60, 0.33)
    assert p == 0.33 and spread == pytest.approx(0.5)
    assert clean_mid(None, None, None, 0.7)[0] == 0.7


def test_pick_category():
    assert pick_category(["Fed", "Economy", "Trump"]) == "economy"
    assert pick_category(["NBA", "crypto"]) == "sports"
    assert pick_category(["unknown"]) is None


# ------------------------------------------------------------------ CSV
def test_num_parsing():
    assert _num("1,234.56") == 1234.56
    assert _num("1.234,56") == 1234.56
    assert _num("0,5") == 0.5
    assert _num("$12") == 12
    assert _num("(3.5)") == -3.5
    assert _num("") is None and _num("n/a") is None


def test_generic_csv_with_semicolons_and_type_column():
    rows = {d.symbol: d for d in parse_csv(b"Symbol;Quantity;Price;Type\nAAPL;10;190,5;Stock\nbtc;0,25;;Crypto\n")}
    assert rows["AAPL"].quantity == 10 and rows["AAPL"].price_usd == 190.5
    assert rows["BTC"].quantity == 0.25


def test_trading212_history_export_nets_buys_and_sells():
    csv = (
        b"Action,Time,ISIN,Ticker,Name,No. of shares,Price / share,Currency (Price / share)\n"
        b"Deposit,2026-01-01,,,,,,\n"
        b"Market buy,2026-01-02,US67066G1040,NVDA,NVIDIA,10,120,USD\n"
        b"Market buy,2026-02-02,US67066G1040,NVDA,NVIDIA,5,130,USD\n"
        b"Market sell,2026-03-02,US67066G1040,NVDA,NVIDIA,3,140,USD\n"
        b"Dividend (Ordinary),2026-03-05,US67066G1040,NVDA,NVIDIA,12,0.01,USD\n"
        b"Market buy,2026-03-02,IE00B3RBWM25,VWRL,Vanguard,2,100,GBP\n"
    )
    rows = {d.symbol: d for d in parse_csv(csv)}
    assert rows["NVDA"].quantity == 12
    assert rows["VWRL"].quantity == 2


def test_ibkr_activity_statement_open_positions():
    csv = (
        b"Statement,Header,Field Name,Field Value\n"
        b"Statement,Data,Title,Activity Statement\n"
        b"Open Positions,Header,DataDiscriminator,Asset Category,Currency,Symbol,Quantity,Mult,Cost Price,"
        b"Cost Basis,Close Price,Value,Unrealized P/L,Code\n"
        b"Open Positions,Data,Summary,Stocks,USD,AAPL,15,1,150,2250,190,2850,600,\n"
        b"Open Positions,Data,Summary,Stocks,GBP,VWRL,100,1,90,9000,110,11000,2000,\n"
        b"Open Positions,Total,,Stocks,USD,,,,,2250,,2850,600,\n"
    )
    rows = {d.symbol: d for d in parse_csv(csv)}
    assert rows["AAPL"].quantity == 15 and rows["AAPL"].price_usd == 190
    assert rows["VWRL"].quantity == 100 and rows["VWRL"].price_usd is None  # GBP price is not USD


def test_coinbase_export_with_preamble_and_converts():
    csv = (
        b"You can use this transaction report to inform your likely tax obligations.\n"
        b"\n"
        b"Transactions\n"
        b"User,someone,abc\n"
        b"ID,Timestamp,Transaction Type,Asset,Quantity Transacted,Price Currency,Price at Transaction,Notes\n"
        b"1,2026-01-01,Buy,BTC,0.5,USD,40000,\n"
        b"2,2026-01-02,Send,BTC,0.1,USD,41000,\n"
        b"3,2026-01-03,Convert,BTC,0.1,USD,42000,Converted 0.1 BTC to 1.5 ETH\n"
        b"4,2026-01-04,Rewards Income,SOL,2,USD,60,\n"
        b"5,2026-01-05,Deposit,USD,1000,USD,1,\n"
    )
    rows = {d.symbol: d for d in parse_csv(csv)}
    assert rows["BTC"].quantity == pytest.approx(0.3)
    assert rows["ETH"].quantity == pytest.approx(1.5)
    assert rows["SOL"].quantity == 2
    assert "USD" not in rows


def test_csv_without_columns_is_rejected():
    with pytest.raises(SourceError):
        parse_csv(b"foo,bar\n1,2\n")


def test_t212_ticker_mapping():
    assert t212_to_yahoo("AAPL_US_EQ") == ("AAPL", "AAPL")
    assert t212_to_yahoo("VUSAl_EQ") == ("VUSA", "VUSA.L")
    assert t212_to_yahoo("SAPd_EQ") == ("SAP", "SAP.DE")
    assert t212_to_yahoo("BRK_B_US_EQ") == ("BRK.B", "BRK-B")


# ------------------------------------------------------------------ sqlite
def test_db_accounts_holdings_and_secrets(tmp_path):
    db = Database(tmp_path / "t.db")
    assert db.execute("PRAGMA journal_mode")[0][0] == "wal"
    sealed = db.secrets.seal({"api_key": "k", "api_secret": "s"})
    assert "k" not in sealed.split(":", 1)[1] or len(sealed) > 20
    acc = db.accounts.add(AccountRow(id="a1", session="s1", provider="trading212", label="T212", secret_ref=sealed))
    assert db.accounts.credentials(acc) == {"api_key": "k", "api_secret": "s"}
    assert db.secrets.open("v1:" + "A" * 40) is None
    db.holdings.replace(
        "a1",
        [
            HoldingRow(
                id="h1",
                account_id="a1",
                session="s1",
                symbol="NVDA",
                name="NVIDIA",
                asset_class="equity",
                quantity=2,
                price_usd=100,
                value_usd=200,
                source="trading212",
                price_key="yahoo:NVDA",
            )
        ],
    )
    assert [h.symbol for h in db.holdings.list("s1")] == ["NVDA"]
    assert db.accounts.list("other") == []
    db.holdings.update_prices([(110.0, 220.0, 1.5, "h1")])
    assert db.holdings.list("s1")[0].value_usd == 220.0
    assert db.accounts.delete("s1", "a1") and db.holdings.list("s1") == []
    assert not db.accounts.delete("s1", "a1")
    db.close()


def test_secret_key_persists_between_instances(tmp_path):
    a = Database(tmp_path / "x.db")
    token = a.secrets.seal({"k": 1})
    a.close()
    b = Database(tmp_path / "x.db")
    assert b.secrets.open(token) == {"k": 1}
    b.close()


def test_days_helpers_roundtrip():
    from app.providers.markets.base import days_until, parse_dt

    end = datetime.now(UTC) + timedelta(days=10)
    assert days_until(parse_dt(end.isoformat())) == pytest.approx(10, abs=0.01)
    assert parse_dt("2026-12-09T18:59:00Z").tzinfo is not None
