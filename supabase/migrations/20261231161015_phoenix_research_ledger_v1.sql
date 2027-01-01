-- PHOENIX EUR/USD paper research ledger v1.
-- No trade execution, no client-role access, append-only research evidence.
REVOKE EXECUTE ON FUNCTION public.rls_auto_enable() FROM PUBLIC, anon, authenticated;

CREATE TABLE IF NOT EXISTS public.phoenix_market_candles (
 feed_id text NOT NULL, pair text NOT NULL CHECK(pair='EURUSD'),
 timeframe text NOT NULL CHECK(timeframe IN ('M1','M15')),
 candle_open_time timestamptz NOT NULL,
 open_price numeric(20,10) NOT NULL CHECK(open_price>0),
 high_price numeric(20,10) NOT NULL CHECK(high_price>0),
 low_price numeric(20,10) NOT NULL CHECK(low_price>0),
 close_price numeric(20,10) NOT NULL CHECK(close_price>0),
 volume numeric(24,8), source_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
 received_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(feed_id,pair,timeframe,candle_open_time),
 CHECK(high_price>=greatest(open_price,close_price,low_price)),
 CHECK(low_price<=least(open_price,close_price,high_price)),
 CHECK(volume IS NULL OR volume>=0)
);
CREATE INDEX IF NOT EXISTS phoenix_market_candles_time_idx
 ON public.phoenix_market_candles(pair,timeframe,candle_open_time DESC);

CREATE TABLE IF NOT EXISTS public.phoenix_model_versions (
 model_version text PRIMARY KEY, pair text NOT NULL DEFAULT 'EURUSD' CHECK(pair='EURUSD'),
 feed_id text NOT NULL, code_commit text,
 artifact_sha256 text CHECK(artifact_sha256 IS NULL OR artifact_sha256~'^[a-f0-9]{64}$'),
 entry_delay_seconds integer NOT NULL DEFAULT 60 CHECK(entry_delay_seconds=60),
 expiry_seconds integer NOT NULL DEFAULT 900 CHECK(expiry_seconds=900),
 model_metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS public.phoenix_predictions (
 prediction_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 pair text NOT NULL DEFAULT 'EURUSD' CHECK(pair='EURUSD'),
 feed_id text NOT NULL, signal_candle_time timestamptz NOT NULL,
 scheduled_entry_time timestamptz NOT NULL, expiry_time timestamptz NOT NULL,
 p_sell double precision NOT NULL CHECK(p_sell BETWEEN 0 AND 1),
 p_wait double precision NOT NULL CHECK(p_wait BETWEEN 0 AND 1),
 p_buy double precision NOT NULL CHECK(p_buy BETWEEN 0 AND 1),
 signal text NOT NULL CHECK(signal IN ('BUY','SELL','NO SIGNAL')),
 confidence double precision CHECK(confidence IS NULL OR confidence BETWEEN 0 AND 1),
 model_version text NOT NULL REFERENCES public.phoenix_model_versions(model_version),
 features jsonb NOT NULL DEFAULT '{}'::jsonb,
 decision_metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(feed_id,pair,signal_candle_time,model_version),
 CHECK(abs((p_sell+p_wait+p_buy)-1.0)<=0.00001),
 CHECK(scheduled_entry_time=signal_candle_time+interval '60 seconds'),
 CHECK(expiry_time=scheduled_entry_time+interval '15 minutes')
);
CREATE INDEX IF NOT EXISTS phoenix_predictions_expiry_idx
 ON public.phoenix_predictions(expiry_time) WHERE signal IN ('BUY','SELL');

CREATE TABLE IF NOT EXISTS public.phoenix_prediction_events (
 event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 prediction_id uuid NOT NULL REFERENCES public.phoenix_predictions(prediction_id),
 event_type text NOT NULL CHECK(event_type IN ('OUTCOME_VERIFIED','SIGNAL_CANCELLED','SIGNAL_REJECTED','OUTCOME_UNAVAILABLE')),
 outcome smallint CHECK(outcome IN (-1,0,1)), verification_source text,
 entry_time timestamptz, expiry_time timestamptz, entry_price numeric(20,10), exit_price numeric(20,10),
 event_details jsonb NOT NULL DEFAULT '{}'::jsonb, occurred_at timestamptz NOT NULL DEFAULT now(),
 CHECK((event_type='OUTCOME_VERIFIED' AND outcome IS NOT NULL
  AND verification_source IS NOT NULL AND length(trim(verification_source))>0
  AND entry_time IS NOT NULL AND expiry_time IS NOT NULL
  AND entry_price IS NOT NULL AND entry_price>0 AND exit_price IS NOT NULL AND exit_price>0
  AND ((outcome=1 AND exit_price>entry_price) OR (outcome=-1 AND exit_price<entry_price)
       OR (outcome=0 AND exit_price=entry_price)))
  OR (event_type<>'OUTCOME_VERIFIED' AND outcome IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS phoenix_one_verified_outcome_per_prediction
 ON public.phoenix_prediction_events(prediction_id) WHERE event_type='OUTCOME_VERIFIED';
CREATE INDEX IF NOT EXISTS phoenix_prediction_events_prediction_idx
 ON public.phoenix_prediction_events(prediction_id,occurred_at);

CREATE TABLE IF NOT EXISTS public.phoenix_model_evaluations (
 evaluation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 model_version text NOT NULL REFERENCES public.phoenix_model_versions(model_version),
 evaluation_type text NOT NULL CHECK(evaluation_type IN ('WALK_FORWARD','LOCKBOX','FORWARD_PAPER','SHADOW')),
 data_source text NOT NULL, data_start timestamptz, data_end timestamptz,
 sample_count integer NOT NULL CHECK(sample_count>=0),
 signal_count integer NOT NULL CHECK(signal_count>=0 AND signal_count<=sample_count),
 wins integer NOT NULL DEFAULT 0 CHECK(wins>=0), losses integer NOT NULL DEFAULT 0 CHECK(losses>=0),
 ties integer NOT NULL DEFAULT 0 CHECK(ties>=0),
 accuracy double precision CHECK(accuracy IS NULL OR accuracy BETWEEN 0 AND 1),
 accuracy_wilson_95_lower double precision CHECK(accuracy_wilson_95_lower IS NULL OR accuracy_wilson_95_lower BETWEEN 0 AND 1),
 accuracy_wilson_95_upper double precision CHECK(accuracy_wilson_95_upper IS NULL OR accuracy_wilson_95_upper BETWEEN 0 AND 1),
 coverage double precision CHECK(coverage IS NULL OR coverage BETWEEN 0 AND 1),
 brier_score double precision CHECK(brier_score IS NULL OR brier_score>=0),
 log_loss double precision CHECK(log_loss IS NULL OR log_loss>=0), expectancy_per_stake double precision,
 metrics jsonb NOT NULL DEFAULT '{}'::jsonb, evaluated_at timestamptz NOT NULL DEFAULT now(),
 CHECK(data_end IS NULL OR data_start IS NULL OR data_end>=data_start),
 CHECK(wins+losses+ties<=signal_count)
);
CREATE TABLE IF NOT EXISTS public.phoenix_feed_health_events (
 health_event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 feed_id text NOT NULL, pair text NOT NULL DEFAULT 'EURUSD' CHECK(pair='EURUSD'),
 status text NOT NULL CHECK(status IN ('HEALTHY','DEGRADED','STALE','FAILED','UNKNOWN')),
 observed_at timestamptz NOT NULL DEFAULT now(), details jsonb NOT NULL DEFAULT '{}'::jsonb
);

ALTER TABLE public.phoenix_market_candles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.phoenix_model_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.phoenix_predictions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.phoenix_prediction_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.phoenix_model_evaluations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.phoenix_feed_health_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.phoenix_market_candles,public.phoenix_model_versions,public.phoenix_predictions,
 public.phoenix_prediction_events,public.phoenix_model_evaluations,public.phoenix_feed_health_events
 FROM PUBLIC,anon,authenticated;
GRANT SELECT,INSERT ON public.phoenix_market_candles,public.phoenix_model_versions,public.phoenix_predictions,
 public.phoenix_prediction_events,public.phoenix_model_evaluations,public.phoenix_feed_health_events TO service_role;

CREATE OR REPLACE FUNCTION public.phoenix_reject_mutation()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'PHOENIX research ledger is append-only'; END;
$$;
REVOKE ALL ON FUNCTION public.phoenix_reject_mutation() FROM PUBLIC,anon,authenticated;
DO $$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['phoenix_market_candles','phoenix_model_versions','phoenix_predictions',
  'phoenix_prediction_events','phoenix_model_evaluations','phoenix_feed_health_events']
 LOOP
  EXECUTE format('DROP TRIGGER IF EXISTS %I ON public.%I',t||'_immutable',t);
  EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON public.%I FOR EACH ROW EXECUTE FUNCTION public.phoenix_reject_mutation()',t||'_immutable',t);
 END LOOP;
END;
$$;
