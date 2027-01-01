-- PHOENIX 3: support both approved major pairs in the research ledger.
-- This widens pair constraints only; it does not rewrite or delete existing EURUSD rows.
ALTER TABLE public.phoenix_market_candles
  DROP CONSTRAINT IF EXISTS phoenix_market_candles_pair_check;
ALTER TABLE public.phoenix_market_candles
  ADD CONSTRAINT phoenix_market_candles_pair_check CHECK (pair IN ('EURUSD','GBPUSD'));

ALTER TABLE public.phoenix_model_versions
  DROP CONSTRAINT IF EXISTS phoenix_model_versions_pair_check;
ALTER TABLE public.phoenix_model_versions
  ADD CONSTRAINT phoenix_model_versions_pair_check CHECK (pair IN ('EURUSD','GBPUSD'));

ALTER TABLE public.phoenix_predictions
  DROP CONSTRAINT IF EXISTS phoenix_predictions_pair_check;
ALTER TABLE public.phoenix_predictions
  ADD CONSTRAINT phoenix_predictions_pair_check CHECK (pair IN ('EURUSD','GBPUSD'));

ALTER TABLE public.phoenix_feed_health_events
  DROP CONSTRAINT IF EXISTS phoenix_feed_health_events_pair_check;
ALTER TABLE public.phoenix_feed_health_events
  ADD CONSTRAINT phoenix_feed_health_events_pair_check CHECK (pair IN ('EURUSD','GBPUSD'));

COMMENT ON CONSTRAINT phoenix_market_candles_pair_check ON public.phoenix_market_candles
  IS 'PHOENIX 3 supports EURUSD and GBPUSD research feeds.';
COMMENT ON CONSTRAINT phoenix_model_versions_pair_check ON public.phoenix_model_versions
  IS 'PHOENIX 3 supports independently versioned EURUSD and GBPUSD models.';
COMMENT ON CONSTRAINT phoenix_predictions_pair_check ON public.phoenix_predictions
  IS 'PHOENIX 3 stores EURUSD and GBPUSD forecasts independently.';
COMMENT ON CONSTRAINT phoenix_feed_health_events_pair_check ON public.phoenix_feed_health_events
  IS 'PHOENIX 3 tracks EURUSD and GBPUSD feed health independently.';
