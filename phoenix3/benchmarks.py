from __future__ import annotations

import numpy as np
from .validation import wilson

PAYOUT_GRID = tuple(round(float(x), 2) for x in np.arange(0.50, 0.951, 0.05))


def trade_summary(actual_returns, decisions, payout):
    returns = np.asarray(actual_returns, dtype=float)
    decisions = np.asarray(decisions, dtype=int)
    mask = decisions != 0
    signed = returns[mask] * decisions[mask]
    wins = int((signed > 0).sum())
    losses = int((signed < 0).sum())
    ties = int((signed == 0).sum())
    decided = wins + losses
    pnl = np.where(signed > 0, payout, np.where(signed < 0, -1.0, 0.0))
    return {
        "signals": int(mask.sum()),
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "accuracy_pct_excluding_ties": 100 * wins / decided if decided else 0.0,
        "accuracy_wilson_95_pct": [100 * v for v in wilson(wins, decided)],
        "net_profit_stakes": float(pnl.sum()),
        "expectancy_per_stake": float(pnl.mean()) if len(pnl) else 0.0,
    }


def payout_sensitivity(actual_returns, decisions):
    return {
        f"{payout:.2f}": {
            **trade_summary(actual_returns, decisions, payout),
            "break_even_win_rate_pct": 100.0 / (1.0 + payout),
        }
        for payout in PAYOUT_GRID
    }


def frequency_matched_random(actual_returns, decisions, payout, simulations=1000, seed=20261231):
    returns = np.asarray(actual_returns, dtype=float)
    decisions = np.asarray(decisions, dtype=int)
    n = int(np.count_nonzero(decisions))
    buys = int(np.count_nonzero(decisions == 1))
    sells = int(np.count_nonzero(decisions == -1))
    if n == 0:
        return {"simulations": simulations, "signals_matched": 0, "mean_expectancy": None,
                "p95_expectancy": None, "probability_random_at_least_model": None}
    rng = np.random.default_rng(seed)
    random_ev = np.empty(simulations)
    for i in range(simulations):
        positions = rng.choice(len(returns), size=n, replace=False)
        sides = np.array([-1] * sells + [1] * buys, dtype=int)
        rng.shuffle(sides)
        signed = returns[positions] * sides
        pnl = np.where(signed > 0, payout, np.where(signed < 0, -1.0, 0.0))
        random_ev[i] = pnl.mean()
    model_ev = trade_summary(returns, decisions, payout)["expectancy_per_stake"]
    return {
        "simulations": simulations,
        "signals_matched": n,
        "buy_signals_matched": buys,
        "sell_signals_matched": sells,
        "mean_expectancy": float(random_ev.mean()),
        "p95_expectancy": float(np.quantile(random_ev, 0.95)),
        "p99_expectancy": float(np.quantile(random_ev, 0.99)),
        "probability_random_at_least_model": float(np.mean(random_ev >= model_ev)),
        "model_expectancy": model_ev,
    }


def momentum_baseline(selection_feature, selection_returns, test_feature, test_returns, payout):
    sx = np.asarray(selection_feature, dtype=float)
    sr = np.asarray(selection_returns, dtype=float)
    tx = np.asarray(test_feature, dtype=float)
    tr = np.asarray(test_returns, dtype=float)
    break_even = 1.0 / (1.0 + payout)
    best = None
    for quantile in np.arange(0.50, 0.951, 0.05):
        threshold = float(np.quantile(np.abs(sx), quantile))
        mask = np.abs(sx) >= threshold
        if int(mask.sum()) < 30:
            continue
        signed = sr[mask] * np.sign(sx[mask])
        wins = int((signed > 0).sum())
        losses = int((signed < 0).sum())
        decided = wins + losses
        pnl = np.where(signed > 0, payout, np.where(signed < 0, -1.0, 0.0))
        ev = float(pnl.mean())
        if decided and ev > 0 and wilson(wins, decided)[0] > break_even:
            if best is None or ev > best["selection_expectancy"]:
                best = {"absolute_ret8_threshold": threshold, "selection_expectancy": ev}
    if best is None:
        return {"selection": None, "locked_month_test": None,
                "note": "No qualifying threshold met minimum sample and conservative selection gates."}
    decisions = np.zeros(len(tx), dtype=int)
    selected = np.abs(tx) >= best["absolute_ret8_threshold"]
    decisions[selected] = np.sign(tx[selected]).astype(int)
    return {"selection": best, "locked_month_test": trade_summary(tr, decisions, payout)}
