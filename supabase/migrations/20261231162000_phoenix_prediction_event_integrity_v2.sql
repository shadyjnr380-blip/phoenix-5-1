-- PHOENIX ledger v2: enforce event schedule integrity and index model references.
CREATE INDEX IF NOT EXISTS phoenix_predictions_model_version_idx ON public.phoenix_predictions(model_version);
CREATE INDEX IF NOT EXISTS phoenix_model_evaluations_model_version_idx ON public.phoenix_model_evaluations(model_version);
CREATE OR REPLACE FUNCTION public.phoenix_validate_prediction_event()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $function$
DECLARE expected_entry timestamptz; expected_expiry timestamptz;
BEGIN
 IF NEW.event_type='OUTCOME_VERIFIED' THEN
  SELECT p.scheduled_entry_time,p.expiry_time INTO expected_entry,expected_expiry
  FROM public.phoenix_predictions p WHERE p.prediction_id=NEW.prediction_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Unknown PHOENIX prediction'; END IF;
  IF NEW.entry_time IS DISTINCT FROM expected_entry OR NEW.expiry_time IS DISTINCT FROM expected_expiry THEN
   RAISE EXCEPTION 'Verified outcome timestamps do not match scheduled entry and expiry';
  END IF;
  IF clock_timestamp()<expected_expiry THEN RAISE EXCEPTION 'Cannot verify an outcome before its scheduled expiry'; END IF;
 END IF;
 RETURN NEW;
END;
$function$;
REVOKE ALL ON FUNCTION public.phoenix_validate_prediction_event() FROM PUBLIC,anon,authenticated;
DROP TRIGGER IF EXISTS phoenix_prediction_event_schedule_guard ON public.phoenix_prediction_events;
CREATE TRIGGER phoenix_prediction_event_schedule_guard BEFORE INSERT ON public.phoenix_prediction_events
 FOR EACH ROW EXECUTE FUNCTION public.phoenix_validate_prediction_event();