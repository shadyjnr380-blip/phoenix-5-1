import pandas as pd
import pytest

from phoenix.data import merge_history, to_timeframe


def candles(start, count):
    index = pd.date_range(
        start=start,
        periods=count,
        freq="min",
        tz="UTC",
    )
    return pd.DataFrame(
        {
            "open": [1.1000] * count,
            "high": [1.1010] * count,
            "low": [1.0990] * count,
            "close": [1.1005] * count,
        },
        index=index,
    )


def test_merge_preserves_older_history():
    old = candles("2026-01-01 00:00", 10)
    new = candles("2026-01-01 00:10", 5)

    merged = merge_history(old, new)

    assert len(merged) == 15
    assert merged.index.min() == old.index.min()
    assert merged.index.max() == new.index.max()


def test_new_download_wins_on_duplicate_timestamp():
    old = candles("2026-01-01 00:00", 5)
    new = candles("2026-01-01 00:04", 3)
    new.loc[new.index[0], "close"] = 1.1050
    new.loc[new.index[0], "high"] = 1.1060

    merged = merge_history(old, new)

    assert len(merged) == 7
    assert merged.loc[new.index[0], "close"] == pytest.approx(1.1050)


def test_invalid_ohlc_rows_are_removed():
    data = candles("2026-01-01 00:00", 3)
    data.iloc[1, data.columns.get_loc("high")] = 1.0

    merged = merge_history(data, pd.DataFrame())

    assert len(merged) == 2


def test_misaligned_minute_timestamps_are_removed():
    data = candles("2026-01-01 00:00", 3)
    extra = data.iloc[[0]].copy()
    extra.index = extra.index + pd.Timedelta(seconds=30)

    merged = merge_history(data, extra)

    assert len(merged) == 3
    assert all(merged.index.second == 0)


def test_timeframe_rejects_incomplete_group():
    data = candles("2026-01-01 00:00", 10)
    data = data.drop(data.index[2])

    result = to_timeframe(data, 5)

    # First 5-minute group is incomplete; second is complete.
    assert len(result) == 1
    assert result.index[0] == pd.Timestamp(
        "2026-01-01 00:10", tz="UTC"
    )


def test_timeframe_aggregates_complete_group():
    data = candles("2026-01-01 00:00", 5)

    result = to_timeframe(data, 5)

    assert len(result) == 1
    assert result.iloc[0]["open"] == pytest.approx(1.1000)
    assert result.iloc[0]["high"] == pytest.approx(1.1010)
    assert result.iloc[0]["low"] == pytest.approx(1.0990)
    assert result.iloc[0]["close"] == pytest.approx(1.1005)
