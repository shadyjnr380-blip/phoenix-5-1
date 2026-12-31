import logging
import time

import pandas as pd

from .common import ROOT, is_session, pip_size
from .data import load_pair, build_timeframes
from .features import make_features, FEATURES
from .model import LogisticModel
from .risk import size_lots


def _fresh_closed_data(timestamp, max_age_minutes=30):
    """Reject stale or future-dated signal candles."""
    ts = pd.Timestamp(timestamp)

    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")

    now = pd.Timestamp.now(tz="UTC")
    age_minutes = (now - ts).total_seconds() / 60.0

    return -2.0 <= age_minutes <= float(max_age_minutes)


def paper_loop(cfg):
    logging.info("Paper mode started. No broker orders are sent.")

    (ROOT / "reports").mkdir(exist_ok=True)
    journal = ROOT / "reports" / "paper_signals.csv"
    max_age = float(cfg.get("max_live_data_age_minutes", 30))

    while True:
        try:
            for pair in cfg["pairs"]:
                try:
                    m1 = load_pair(
                        pair,
                        days=10,
                        batch_days=5,
                        refresh=True,
                    )

                    tfs = build_timeframes(m1)
                    f = make_features(tfs).dropna(
                        subset=FEATURES + [
                            "atr", "h1_trend", "h4_trend"
                        ]
                    )

                    if f.empty:
                        logging.warning("%s: no complete feature rows.", pair)
                        continue

                    ts = f.index[-1]

                    if not _fresh_closed_data(ts, max_age):
                        logging.warning(
                            "%s: latest candle is stale or future-dated; "
                            "skipping paper alert.",
                            pair,
                        )
                        continue

                    if not is_session(ts, cfg):
                        continue

                    model_path = ROOT / "models" / f"{pair}.json"
                    if not model_path.is_file() or model_path.stat().st_size == 0:
                        logging.warning(
                            "%s: no valid model file; skipping.", pair
                        )
                        continue

                    model = LogisticModel.load(model_path)
                    row = f.iloc[-1]

                    p = float(
                        model.predict_proba(
                            f[FEATURES].iloc[[-1]].values
                        )[0]
                    )

                    side = 0
                    if (
                        p >= cfg["probability_threshold"]
                        and row.h1_trend > 0
                        and row.h4_trend >= 0
                    ):
                        side = 1
                    elif (
                        p <= 1 - cfg["probability_threshold"]
                        and row.h1_trend < 0
                        and row.h4_trend <= 0
                    ):
                        side = -1

                    if side == 0:
                        continue

                    entry = float(row.close)
                    atr = float(row.atr)

                    if not pd.notna(atr) or atr <= 0:
                        continue

                    stop = entry - side * cfg["stop_atr"] * atr
                    target = entry + side * cfg["target_atr"] * atr

                    pip = pip_size(pair, cfg)
                    lots, _ = size_lots(
                        cfg["starting_balance"],
                        cfg["risk_per_trade"],
                        entry,
                        stop,
                        pair,
                        pip,
                    )

                    if lots < 0.01:
                        continue

                    pip_value = (
                        100000.0 * pip
                        if pair.endswith("USD")
                        else 100000.0 * pip / entry
                    )

                    actual_risk_cash = (
                        lots * (abs(entry - stop) / pip) * pip_value
                    )

                    rec = {
                        "time": str(ts),
                        "pair": pair,
                        "side": "BUY" if side == 1 else "SELL",
                        "probability_up": p,
                        "entry_reference": entry,
                        "stop": stop,
                        "target": target,
                        "lots": lots,
                        "risk_budget_usd": actual_risk_cash,
                        "status": "PAPER ALERT ONLY",
                    }

                    logging.info("PAPER SIGNAL: %s", rec)

                    new = pd.DataFrame([rec])

                    if journal.exists():
                        old = pd.read_csv(journal)

                        duplicate = (
                            (old.pair == pair)
                            & (old.time == str(ts))
                        ).any()

                        if not duplicate:
                            pd.concat(
                                [old, new],
                                ignore_index=True,
                            ).to_csv(journal, index=False)
                    else:
                        new.to_csv(journal, index=False)

                except Exception as exc:
                    logging.exception(
                        "%s paper analysis error: %s", pair, exc
                    )

            time.sleep(int(cfg["paper_poll_minutes"]) * 60)

        except KeyboardInterrupt:
            logging.info("Paper mode stopped by user.")
            break

        except Exception:
            logging.exception("Paper loop recovered from error.")
            time.sleep(30)
