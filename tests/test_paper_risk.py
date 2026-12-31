import pandas as pd
import pytest

from phoenix.paper import _portfolio_budget_allows


NOW = pd.Timestamp("2026-12-31T06:00:00Z")
CFG = {
    "starting_balance": 10000,
    "max_portfolio_risk_pct": 0.0075,
    "max_trades_per_day": 3,
}


def write_journal(path, rows):
    pd.DataFrame(rows).to_csv(path, index=False)


def row(pair, timestamp, risk):
    return {
        "pair": pair,
        "time": timestamp,
        "risk_budget_usd": risk,
    }


def test_allows_first_alert(tmp_path):
    journal = tmp_path / "paper_signals.csv"
    assert _portfolio_budget_allows(
        journal, "EURUSD", NOW, 25, CFG, NOW
    )


def test_blocks_duplicate_alert(tmp_path):
    journal = tmp_path / "paper_signals.csv"
    write_journal(journal, [row("EURUSD", NOW.isoformat(), 25)])
    assert not _portfolio_budget_allows(
        journal, "EURUSD", NOW, 10, CFG, NOW
    )


def test_blocks_portfolio_risk_over_cap(tmp_path):
    journal = tmp_path / "paper_signals.csv"
    write_journal(journal, [
        row("EURUSD", NOW.isoformat(), 50),
    ])
    assert not _portfolio_budget_allows(
        journal, "GBPUSD", NOW, 30, CFG, NOW
    )


def test_blocks_daily_alert_limit(tmp_path):
    journal = tmp_path / "paper_signals.csv"
    write_journal(journal, [
        row("EURUSD", NOW.isoformat(), 10),
        row("USDCAD", NOW.isoformat(), 10),
        row("GBPUSD", NOW.isoformat(), 10),
    ])
    assert not _portfolio_budget_allows(
        journal, "EURUSD", NOW + pd.Timedelta(minutes=15),
        10, CFG, NOW
    )


def test_ignores_previous_utc_day(tmp_path):
    journal = tmp_path / "paper_signals.csv"
    yesterday = NOW - pd.Timedelta(days=1)
    write_journal(journal, [
        row("EURUSD", yesterday.isoformat(), 70),
    ])
    assert _portfolio_budget_allows(
        journal, "GBPUSD", NOW, 25, CFG, NOW
    )


def test_invalid_journal_risk_fails_closed(tmp_path):
    journal = tmp_path / "paper_signals.csv"
    write_journal(journal, [
        row("EURUSD", NOW.isoformat(), "not-a-number"),
    ])
    with pytest.raises(ValueError):
        _portfolio_budget_allows(
            journal, "GBPUSD", NOW, 10, CFG, NOW
        )
