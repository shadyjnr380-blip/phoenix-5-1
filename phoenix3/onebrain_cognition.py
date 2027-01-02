"""OneBrain cognitive research layer: reasoning, curiosity, memory and explanations.

This layer produces research decisions only. It never emits trading instructions
or promotes historical reference models into broker/live execution.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd



def _independent_critique(
    symbol: str,
    findings: list[dict[str, Any]],
    model_research: dict[str, Any],
    pattern_studies: dict[str, Any],
) -> dict[str, Any]:
    """Generate research hypotheses, then challenge them with separate checks.

    This is a deterministic adversarial review, not a second trained AI model.
    It deliberately requires replication before treating an observation as robust.
    """
    hypotheses: list[dict[str, Any]] = []
    challenges: list[dict[str, Any]] = []

    if findings:
        hypotheses.append({
            "id": f"{symbol}:recent-volatility-regime-change",
            "claim": "Recent market volatility may represent a change in the instrument's current regime.",
            "evidence": [item["finding"] for item in findings],
        })
        challenges.append({
            "hypothesis_id": hypotheses[-1]["id"],
            "counter_evidence": [
                "A short recent window can be dominated by one unusual event.",
                "A volatility change does not establish a directional or tradable edge.",
                "The same condition must recur in separate time periods to establish stability.",
            ],
            "verdict": "NEEDS_REPLICATION",
            "next_test": "Measure the same condition on multiple non-overlapping future windows and compare its frequency with the historical baseline.",
        })

    test = model_research.get("locked_chronological_test") or {}
    balanced = test.get("balanced_accuracy_pct")
    rows = int(test.get("rows") or 0)
    # A model must beat transparent baselines on the same locked rows;
    # merely exceeding the three-class chance level is not enough.
    baselines = model_research.get("locked_test_baselines") or {}
    comparable_baselines = {
        name: result for name, result in baselines.items()
        if isinstance(result, dict)
        and result.get("balanced_accuracy_pct") is not None
    }
    strongest_baseline_name = None
    strongest_baseline_score = None
    if comparable_baselines:
        strongest_baseline_name, strongest_baseline = max(
            comparable_baselines.items(),
            key=lambda item: float(item[1]["balanced_accuracy_pct"]),
        )
        strongest_baseline_score = float(strongest_baseline["balanced_accuracy_pct"])
    model_id = f"{symbol}:historical-model-edge"
    if balanced is not None and rows >= 50:
        model_score = float(balanced)
        baseline_beaten = (
            strongest_baseline_score is None
            or model_score > strongest_baseline_score
        )
        hypotheses.append({
            "id": model_id,
            "claim": "The selected historical model may contain information about the next M15 bar.",
            "evidence": {
                "locked_test_balanced_accuracy_pct": balanced,
                "locked_test_rows": rows,
                "locked_test_macro_f1_pct": test.get("macro_f1_pct"),
                "locked_test_log_loss": test.get("log_loss"),
                "locked_test_brier_score": test.get("brier_score"),
                "locked_test_baselines": comparable_baselines,
                "strongest_baseline_name": strongest_baseline_name,
                "strongest_baseline_balanced_accuracy_pct": strongest_baseline_score,
                "balanced_accuracy_margin_over_strongest_baseline_pct_points": (
                    round(model_score - strongest_baseline_score, 4)
                    if strongest_baseline_score is not None else None
                ),
            },
        })
        counter_evidence = [
            "One chronological holdout can be affected by the specific market regime in that period.",
            "A point estimate does not show uncertainty or statistical significance.",
            "Balanced accuracy alone does not prove calibration, profitability, or resilience to spreads and execution costs.",
            "The historical feed is Dukascopy BID FX, not Pocket Option OTC.",
        ]
        if not baseline_beaten:
            counter_evidence.append(
                "The model did not beat the strongest simple baseline on the identical locked test rows."
            )
        challenges.append({
            "hypothesis_id": model_id,
            "counter_evidence": counter_evidence,
            "verdict": (
                "NEEDS_REPLICATION"
                if baseline_beaten and model_score > (100.0 / 3.0)
                else "NOT_SUPPORTED_BY_CURRENT_TEST"
            ),
            "next_test": "Run repeated walk-forward evaluations on later untouched periods, require improvement over identical-row baselines, report uncertainty intervals and calibration, then evaluate costs separately on the exact target feed.",
        })

    if not hypotheses:
        hypotheses.append({
            "id": f"{symbol}:insufficient-current-evidence",
            "claim": "There is not yet a sufficiently strong anomaly or model result to support a specific new market hypothesis.",
            "evidence": {"available_pattern_study_groups": sorted(pattern_studies.keys())},
        })
        challenges.append({
            "hypothesis_id": hypotheses[-1]["id"],
            "counter_evidence": [
                "Absence of a detected pattern is not proof that no useful structure exists.",
                "Current feature checks cover only a small portion of possible market behaviour.",
            ],
            "verdict": "INSUFFICIENT_EVIDENCE",
            "next_test": "Expand research questions only after defining a testable hypothesis and a leakage-safe evaluation.",
        })

    accepted = [item["hypothesis_id"] for item in challenges if item["verdict"] == "SUPPORTED_FOR_FURTHER_TESTING"]
    rejected = [item["hypothesis_id"] for item in challenges if item["verdict"] == "NOT_SUPPORTED_BY_CURRENT_TEST"]
    unresolved = [item["hypothesis_id"] for item in challenges if item["verdict"] in ("NEEDS_REPLICATION", "INSUFFICIENT_EVIDENCE")]
    return {
        "reviewer": "independent_rule_based_critic",
        "is_separate_trained_model": False,
        "hypotheses": hypotheses,
        "challenges": challenges,
        "summary": {
            "supported_for_further_testing": accepted,
            "rejected_by_current_evidence": rejected,
            "unresolved_pending_more_evidence": unresolved,
        },
        "autonomy_limits": [
            "May propose and challenge research hypotheses.",
            "May not alter production code, deploy itself, promote models, issue broker instructions, or execute trades.",
        ],
    }

def build_cognitive_review(
    db_path: str | Path,
    symbol: str,
    frame: pd.DataFrame,
    model_research: dict[str, Any],
    pattern_studies: dict[str, Any],
) -> dict[str, Any]:
    """Create an evidence-led review and persist durable, deduplicated memories."""
    db_path = str(db_path)
    with sqlite3.connect(db_path, timeout=30) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS onebrain_research_memory (
            memory_key TEXT PRIMARY KEY,
            symbol TEXT NOT NULL,
            category TEXT NOT NULL,
            finding TEXT NOT NULL,
            evidence_json TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            review_count INTEGER NOT NULL DEFAULT 1
        )""")

    close = pd.to_numeric(frame.get("close"), errors="coerce").dropna()
    returns = np.log(close / close.shift(1)).replace([np.inf, -np.inf], np.nan).dropna()
    findings: list[dict[str, Any]] = []
    if len(returns) >= 100:
        recent = returns.tail(96)
        baseline = returns.iloc[:-96] if len(returns) > 192 else returns
        baseline_std = float(baseline.std()) if len(baseline) else 0.0
        recent_std = float(recent.std()) if len(recent) else 0.0
        if baseline_std > 0 and recent_std / baseline_std >= 1.5:
            findings.append({
                "key": f"{symbol}:volatility-expansion",
                "category": "ANOMALY",
                "finding": "Recent volatility is elevated versus its historical baseline.",
                "evidence": {"recent_96_bar_std": recent_std, "baseline_std": baseline_std,
                             "ratio": recent_std / baseline_std},
            })
        elif baseline_std > 0 and recent_std / baseline_std <= 0.65:
            findings.append({
                "key": f"{symbol}:volatility-contraction",
                "category": "ANOMALY",
                "finding": "Recent volatility is unusually compressed versus its historical baseline.",
                "evidence": {"recent_96_bar_std": recent_std, "baseline_std": baseline_std,
                             "ratio": recent_std / baseline_std},
            })

        last = float(returns.iloc[-1])
        scale = float(returns.tail(96).std())
        if scale > 0 and abs(last) >= 3.0 * scale:
            findings.append({
                "key": f"{symbol}:large-return:{frame.index[-1]}",
                "category": "UNUSUAL_BAR",
                "finding": "The latest completed bar return is unusually large relative to recent volatility.",
                "evidence": {"latest_log_return": last, "recent_std": scale,
                             "absolute_z_score": abs(last) / scale},
            })

    test = model_research.get("locked_chronological_test") or {}
    balanced = test.get("balanced_accuracy_pct")
    macro_f1 = test.get("macro_f1_pct")
    rows = int(test.get("rows") or 0)
    if balanced is None or rows < 50:
        disposition = "INSUFFICIENT_EVIDENCE"
        decision_reason = "The locked chronological test does not yet contain enough evidence for a useful model assessment."
    elif float(balanced) <= 50.0:
        disposition = "NO_DEMONSTRATED_EDGE"
        decision_reason = "The held-out balanced accuracy does not demonstrate performance above the three-class chance baseline."
    else:
        disposition = "CONTINUE_VALIDATION"
        decision_reason = "The held-out result is above the nominal baseline, but needs repeat-period, stability and cost-aware validation before any promotion."

    if findings:
        reasoning = "The review found measurable market-regime changes. These are investigation prompts, not directional forecasts."
    elif disposition == "NO_DEMONSTRATED_EDGE":
        reasoning = "No unusual market condition was detected by the current checks, and the model has not demonstrated a held-out edge. Avoid over-interpreting patterns."
    else:
        reasoning = "Current evidence is limited; retain a cautious research stance and gather more independent observations."

    explanation = {
        "what_was_checked": [
            "Recent return volatility versus a longer historical baseline",
            "Latest completed-bar return outliers",
            "Chronological held-out model performance",
            "Previously stored research memories for this instrument",
        ],
        "evidence": {
            "locked_test_rows": rows,
            "locked_test_balanced_accuracy_pct": balanced,
            "locked_test_macro_f1_pct": macro_f1,
            "anomalies_detected": len(findings),
        },
        "limitations": [
            "This is historical Dukascopy BID M15 research, not Pocket Option OTC evidence.",
            "An anomaly is not a prediction and does not imply BUY or SELL.",
            "No live signal, trade execution, or model promotion is authorized by this review.",
        ],
    }

    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(db_path, timeout=30) as db:
        for item in findings:
            db.execute(
                """INSERT INTO onebrain_research_memory
                (memory_key,symbol,category,finding,evidence_json,first_seen_at,last_seen_at,review_count)
                VALUES(?,?,?,?,?,?,?,1)
                ON CONFLICT(memory_key) DO UPDATE SET
                finding=excluded.finding,evidence_json=excluded.evidence_json,
                last_seen_at=excluded.last_seen_at,
                review_count=onebrain_research_memory.review_count+1""",
                (item["key"], symbol, item["category"], item["finding"],
                 json.dumps(item["evidence"], allow_nan=False), now, now),
            )
        memories = db.execute(
            """SELECT category,finding,evidence_json,first_seen_at,last_seen_at,review_count
            FROM onebrain_research_memory WHERE symbol=?
            ORDER BY last_seen_at DESC LIMIT 20""", (symbol,)
        ).fetchall()

    independent_review = _independent_critique(
        symbol, findings, model_research, pattern_studies,
    )

    return {
        "independent_review": independent_review,
        "reasoning": reasoning,
        "curiosity": {"new_findings": findings, "questions_for_next_review": [
            "Does this condition recur across different months and market regimes?",
            "Does it persist on an untouched future sample?",
            "Does the finding also appear on other pairs without pooling their data?",
        ]},
        "decision": {"research_disposition": disposition, "reason": decision_reason,
                     "trade_instruction": None, "model_promotion_allowed": False},
        "memory": {"stored_findings": [
            {"category": row[0], "finding": row[1], "evidence": json.loads(row[2]),
             "first_seen_at": row[3], "last_seen_at": row[4], "review_count": row[5]}
            for row in memories
        ]},
        "explanation": explanation,
        "communication": {
            "summary": f"{symbol}: {reasoning}",
            "plain_language": decision_reason,
        },
    }
