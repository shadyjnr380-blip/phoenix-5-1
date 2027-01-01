-- The pre-existing ledger migration already installs immutable UPDATE/DELETE
-- triggers on these six tables. Remove only the redundant guard triggers added
-- by phoenix_ledger_append_only_v1; retain the original guards and tightened
-- service_role grants.
DO $$
DECLARE
  t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'phoenix_market_candles',
    'phoenix_model_versions',
    'phoenix_predictions',
    'phoenix_prediction_events',
    'phoenix_model_evaluations',
    'phoenix_feed_health_events'
  ] LOOP
    IF to_regclass(format('public.%I', t)) IS NOT NULL THEN
      EXECUTE format('DROP TRIGGER IF EXISTS phoenix_append_only_guard ON public.%I', t);
    END IF;
  END LOOP;
END;
$$;

DROP FUNCTION IF EXISTS public.phoenix_ledger_reject_mutation_v1();