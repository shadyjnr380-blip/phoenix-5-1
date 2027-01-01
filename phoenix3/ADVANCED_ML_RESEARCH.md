# PHOENIX 3 — advanced machine-learning research programme

## Research conclusion

Do not equate model size or novelty with financial edge. A broad 2026 finance benchmark of 16 deep architectures found that generic Transformers and state-space models could underperform a simple AR(1) baseline; a variable-selection network plus LSTM hybrid was strongest on its reported risk-adjusted objective, while xLSTM was comparatively robust to transaction costs. This supports testing small, finance-tailored hybrids against strong simple baselines rather than replacing the current ensemble with a fashionable foundation model.

A 2025 regime-classification study reports useful results from HMM-generated regime embeddings combined with discriminative kernel models. Recent regime-switching work also motivates conditional experts and dynamic model weighting. These results are hypotheses for EURUSD/GBPUSD M15, not evidence that they will transfer.

## Candidate families to benchmark

1. **Strong tabular baselines:** regularized logistic regression, ExtraTrees, Random Forest and histogram gradient boosting. Keep these as mandatory controls.
2. **Variable-selection recurrent hybrid:** a compact variable-selection network feeding an LSTM. Candidate only; use time-ordered batches and strict chronological calibration.
3. **xLSTM / compact recurrent model:** test only if training data and CPU/RAM budget support it. Compare cost-aware performance, not just classification accuracy.
4. **Regime representation:** HMM or switching-state representation, followed by a discriminative classifier. Fit regime states on each training fold only; do not use full-history state estimates for earlier dates.
5. **Mixture of experts:** regime-conditioned expert weights with shrinkage toward global weights. The new `regime_ensemble.py` helper is a research-only first implementation.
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

## First implementation status

- Added `phoenix3/regime_ensemble.py`: computes regime-conditional expert weights from inner OOF probabilities, with shrinkage toward a global ensemble when regime samples are small; includes a global fallback for unseen regimes.
- Added `phoenix3/tests/test_regime_ensemble.py`: checks small-regime shrinkage, probability normalization, regime application, unseen-regime fallback and invalid-input rejection.
- This helper is deliberately not wired into live inference or the current model tournament yet. It must first be integrated into nested chronological evaluation and shown to improve held-out results.
- Neural candidates are not added as mandatory dependencies yet. Current requirements are deliberately lightweight; add PyTorch only after a controlled resource/cost experiment and an implementation that can be validated on the same folds.

## Selected public research

- Finance-specific benchmark of 16 deep architectures (2026): https://onlinelibrary.wiley.com/doi/full/10.1002/for.70233
- Deep-learning time-series forecasting survey: https://link.springer.com/article/10.1007/s10462-025-11223-9
- HMM + discriminative kernel approach to intraday regime classification (2025): https://link.springer.com/article/10.1007/s11009-025-10148-8
- Purged, embargo and combinatorial purged cross-validation overview: https://random-docs.readthedocs.io/en/latest/implementations/cross_validation.html
- Rigorous model comparisons for low-predictability time series (2025): https://publica-rest.fraunhofer.de/server/api/core/bitstreams/f3f50eab-3d2d-40ec-9795-d4cc3d78d9fe/content
