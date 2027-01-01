from __future__ import annotations

import numpy as np
import pandas as pd

from .benchmarks import trade_summary


def _rule_scores(data: pd.DataFrame) -> dict[str, np.ndarray]:
    """Transparent, causal rule proxies for common discretionary analyst playbooks."""
    required = {
        "ret8", "adx_14", "ema_gap_8_21", "rsi", "structure_break_up_20",
        "structure_break_down_20", "liquidity_sweep_high_rejection_20",
        "liquidity_sweep_low_rejection_20", "pa_lower_wick_fraction",
        "pa_upper_wick_fraction", "regime_trend_efficiency_20",
    }
    missing = required - set(data.columns)
    if missing:
        raise ValueError(f"Analyst benchmark feature schema missing: {sorted(missing)}")
    v = lambda name: pd.to_numeric(data[name], errors="coerce").to_numpy(dtype=float)
    ret8, adx, ema, rsi = v("ret8"), v("adx_14"), v("ema_gap_8_21"), v("rsi")
    efficiency = v("regime_trend_efficiency_20")
    up, down = v("structure_break_up_20"), v("structure_break_down_20")
    sweep_hi, sweep_lo = v("liquidity_sweep_high_rejection_20"), v("liquidity_sweep_low_rejection_20")
    lower_wick, upper_wick = v("pa_lower_wick_fraction"), v("pa_upper_wick_fraction")
    return {
        "human_trend_following": np.sign(ret8) * (adx >= .20) * (np.sign(ret8) == np.sign(ema)) * np.clip(efficiency, 0, 1),
        "human_mean_reversion": np.where(rsi <= .30, 1.0, np.where(rsi >= .70, -1.0, 0.0)) * np.clip(np.abs(rsi - .50) * 2, 0, 1),
        "human_breakout": np.clip(up - down, -1, 1).astype(float),
        "human_liquidity_reversal": np.clip((sweep_lo * (lower_wick >= upper_wick)) - (sweep_hi * (upper_wick >= lower_wick)), -1, 1).astype(float),
    }


def analyst_strategy_tournament(data: pd.DataFrame, actual_returns, selection_rows,
                                locked_test_rows, payout: float) -> dict:
    """Tune only on the development policy slice; inspect the lockbox once, descriptively."""
    returns = np.asarray(actual_returns, dtype=float)
    selection_rows = np.asarray(selection_rows, dtype=int)
    test_rows = np.asarray(locked_test_rows, dtype=int)
    if len(returns) != len(data) or not len(selection_rows) or not len(test_rows):
        raise ValueError("Analyst benchmark arrays must align with non-empty partitions")
    scores = _rule_scores(data)
    scorecard = {}
    quantiles = (.0, .20, .35, .50, .65, .80)
    for name, score in scores.items():
        if not np.isfinite(score).all():
            raise ValueError(f"Analyst strategy {name} contains non-finite scores")
        best = None
        for q in quantiles:
            nonzero = np.abs(score[selection_rows])
            threshold = float(np.quantile(nonzero, q)) if len(nonzero) else 0.0
            decisions = np.where(np.abs(score[selection_rows]) >= max(threshold, 1e-12),
                                 np.sign(score[selection_rows]), 0).astype(int)
            metrics = trade_summary(returns[selection_rows], decisions, payout)
            if metrics["signals"] < 30:
                continue
            candidate = {"threshold_quantile": q, "score_threshold": threshold,
                         "selection": metrics}
            if best is None or metrics["expectancy_per_stake"] > best["selection"]["expectancy_per_stake"]:
                best = candidate
        if best is None:
            scorecard[name] = {"status": "INSUFFICIENT_SELECTION_SIGNALS"}
            continue
        test_decisions = np.where(np.abs(score[test_rows]) >= max(best["score_threshold"], 1e-12),
                                  np.sign(score[test_rows]), 0).astype(int)
        scorecard[name] = {
            "status": "EVALUATED",
            "strategy_type": "transparent rule-based analyst proxy; not a human-subject experiment",
            "selection_threshold": best,
            "locked_test": trade_summary(returns[test_rows], test_decisions, payout),
            "locked_test_coverage_pct": float(100 * np.mean(test_decisions != 0)),
            "locked_test_used_for_selection": False,
        }
    return {
        "purpose": "Benchmark PHOENIX 3 against interpretable trend, mean-reversion, breakout and liquidity-reversal analyst playbook proxies.",
        "selection_partition": "development policy rows only",
        "test_partition": "newest locked month; descriptive only",
        "payout_net_assumption": float(payout),
        "strategies": scorecard,
        "limitation": "These are reproducible rule proxies, not a claim of measured performance from named human analysts.",
        "promotion_status": "NOT_PROMOTED_RESEARCH_ONLY",
    }
