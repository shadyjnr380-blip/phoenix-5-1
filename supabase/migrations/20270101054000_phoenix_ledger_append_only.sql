-- PHOENIX append-only ledger protection.
-- Existing tables were inspected first; this migration adds guards and tightens
-- grants without dropping or rewriting any table or row.
CREATE OR REPLACE FUNCTION public.phoenix_ledger_reject_mutation_v1()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
  RAISE EXCEPTION 'PHOENIX ledger table % is append-only; % is prohibited',
    TG_TABLE_NAME, TG_OP;
END;
$$;

DO $$
DECLARE
  t text;
  rel regclass;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'phoenix_market_candles',
    'phoenix_model_versions',
    'phoenix_predictions',
    'phoenix_prediction_events',
    'phoenix_model_evaluations',
    'phoenix_feed_health_events'
  ] LOOP
    rel := to_regclass(format('public.%I', t));
    IF rel IS NULL THEN
      RAISE EXCEPTION 'Required PHOENIX ledger table public.% is missing', t;
    END IF;

    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);

    IF NOT EXISTS (
      SELECT 1 FROM pg_trigger
      WHERE tgrelid = rel
        AND tgname = 'phoenix_append_only_guard'
        AND NOT tgisinternal
    ) THEN
      EXECUTE format(
        'CREATE TRIGGER phoenix_append_only_guard
         BEFORE UPDATE OR DELETE ON public.%I
         FOR EACH ROW EXECUTE FUNCTION public.phoenix_ledger_reject_mutation_v1()',
        t
      );
    END IF;

    EXECUTE format(
      'REVOKE ALL PRIVILEGES ON TABLE public.%I FROM PUBLIC, anon, authenticated',
      t
    );
    EXECUTE format(
      'REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON TABLE public.%I FROM service_role',
      t
    );
    EXECUTE format(
      'GRANT SELECT, INSERT ON TABLE public.%I TO service_role',
      t
    );
  END LOOP;
END;
$$;

REVOKE ALL ON FUNCTION public.phoenix_ledger_reject_mutation_v1() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.phoenix_ledger_reject_mutation_v1() TO service_role;

COMMENT ON FUNCTION public.phoenix_ledger_reject_mutation_v1()
IS 'Rejects UPDATE and DELETE on PHOENIX append-only market, prediction, outcome, model-version and audit tables.';
