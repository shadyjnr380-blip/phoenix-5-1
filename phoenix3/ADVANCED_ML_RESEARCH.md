# PHOENIX 3 — advanced machine-learning research programme

## Research conclusion

Do not equate model size or novelty with financial edge. A broad 2026 finance benchmark of 16 deep architectures found that generic Transformers and state-space models could underperform a simple AR(1) baseline; a variable-selection network plus LSTM hybrid was strongest on its reported risk-adjusted objective, while xLSTM was comparatively robust to transaction costs. This supports testing small, finance-tailored hybrids against strong simple baselines rather than replacing the current ensemble with a fashionable foundation model.

A 2025 regime-classification study reports useful results from HMM-generated regime embeddings combined with discriminative kernel models. Recent regime-switching work also motivates conditional experts and dynamic model weighting. These results are hypotheses for EURUSD/GBPUSD M15, not evidence that they will transfer.

## Candidate families to benchmark

1. **Strong tabular baselines:** regularized logistic regression, ExtraTrees, Random Forest and histogram gradient boosting. Keep these as mandatory controls.
2. **Variable-selection recurrent hybrid:** a compact variable-selection network feeding an LSTM. Candidate only; use time-ordered batches and strict chronological calibration.
3. **xLSTM / compact recurrent model:** test only if training data and CPU/RAM budget support it. Compare cost-aware performance, not just classification accuracy.
4. **Regime representation:** HMM or switching-state representation, followed by a discriminative classifier. Fit regime states on each training fold only; do not use full-history state estimates for earlier dates.
5. **Mixture of experts:** regime-conditioned expert weights with shrinkage toward global weights. The regime tournament is integrated into research training, locked-test diagnostics and live inference code on the isolated research branch; it remains unapproved for production.
6. **Probabilistic forecasting:** calibrated SELL/WAIT/BUY probabilities, reliability diagrams, Brier/log loss, and prediction intervals/uncertainty. Do not treat confidence as empirical accuracy.
7. **Drift-aware ensembles:** monitor rolling calibration and log loss; propose changes only after minimum sample sizes and independent validation.

## Validation rules

- Every model family must use the exact same time-aligned data, entry schedule, expiry labels and feed provenance.
- Keep outer chronological validation and the final locked holdout untouched. Any architecture, feature, hyperparameter, regime or gating decision must be made inside the training/inner-validation history.
- For overlapping label horizons, purge observations whose label windows overlap and apply an embargo where required.
- Use nested walk-forward selection; regime thresholds, scalers, feature selection, HMM states and probability calibrators are refit inside each fold.
- Report forced BUY/SELL direction separately from qualified trade decisions.
- Report sample count, wins/losses/ties, Wilson interval, coverage, Brier/log loss, calibration, actual-payout break-even and net expectancy.
- Compare against random/frequency-matched, momentum, logistic and other simple baselines. A complex model must beat the best relevant baseline consistently, not merely another weak neural model.
- Evaluate both pair-specific and pooled results, plus London/New York/Asia and trend/range/high-volatility slices. Subgroup findings require adequate sample sizes and confidence intervals.
- Never use Dukascopy BID results as proof of Pocket Option OTC performance.

## Promotion gates

A candidate is research-only until it:
1. passes feature causality and data integrity tests;
2. beats the current champion on nested walk-forward selection without a material calibration or stability regression;
3. beats the champion on a separate chronological validation slice;
4. passes the locked per-direction minimum evidence and positive payout-adjusted expectancy gate;
5. survives forward paper testing on the actual target feed;
6. receives explicit human approval.

No research helper automatically changes production weights or active model artifacts.

## Implementation status

- `phoenix3/regime_ensemble.py` computes regime-conditional expert weights from inner OOF probabilities, shrinks small regimes toward global weights, and falls back globally for unseen regimes.
- `phoenix3/regime_tournament.py` estimates weights from earlier chronological OOF folds and uses a final OOF fold only as a one-time retain/reject gate. The helper falls back when validation data is too small.
- The regime tournament is connected to the research engine and the matching inference path. Historical forced-direction voting uses the same regime-specific active experts as inference. It is not approved for production.
- Added a compact **temporal-window MLP challenger**. It receives an ordered causal context of 10 selected M15 signals at lags 1, 2, 4 and 8, alongside the current feature vector. The context is generated only from previously completed feature rows. The MLP is a feed-forward sequence-window learner, not an LSTM/Transformer.
- The temporal model competes in the same expanding chronological OOF tournament as the regularized logistic, tree and boosting controls. The report records per-candidate locked-test log loss, Brier score, argmax accuracy, directional coverage, wins/losses/ties and Wilson intervals, and compares the temporal challenger with the development-selected non-temporal champion. Locked-test results are descriptive only and never trigger automatic promotion.
- Temporal context and inference alignment have causality tests. CI must pass before interpreting training results.
- No PyTorch dependency was added. The compact scikit-learn MLP keeps the training environment lightweight; recurrent LSTM/xLSTM remain future candidates only if a controlled resource/cost experiment justifies them.
- A research-only two-pair retraining workflow is now triggered by architecture/feature changes on `phoenix-3-research`. It uses Dukascopy BID history and must not be interpreted as Pocket Option OTC or target-feed proof.

## Selected public research

- Finance-specific benchmark of 16 deep architectures (2026): https://onlinelibrary.wiley.com/doi/full/10.1002/for.70233
- Deep-learning time-series forecasting survey: https://link.springer.com/article/10.1007/s10462-025-11223-9
- HMM + discriminative kernel approach to intraday regime classification (2025): https://link.springer.com/article/10.1007/s11009-025-10148-8
- Purged, embargo and combinatorial purged cross-validation overview: https://random-docs.readthedocs.io/en/latest/implementations/cross_validation.html
- Rigorous model comparisons for low-predictability time series (2025): https://publica-rest.fraunhofer.de/server/api/core/bitstreams/f3f50eab-3d2d-40ec-9795-d4cc3d78d9fe/content
