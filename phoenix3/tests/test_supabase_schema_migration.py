from pathlib import Path

def test_supabase_ledger_pair_expansion_is_non_destructive_and_complete():
    migration = Path(__file__).parents[2] / "supabase" / "migrations" / "20270101013000_phoenix_enable_gbpusd.sql"
    sql = migration.read_text()
    for table, constraint in (
        ("phoenix_market_candles", "phoenix_market_candles_pair_check"),
        ("phoenix_model_versions", "phoenix_model_versions_pair_check"),
        ("phoenix_predictions", "phoenix_predictions_pair_check"),
        ("phoenix_feed_health_events", "phoenix_feed_health_events_pair_check"),
    ):
        assert f"ALTER TABLE public.{table}" in sql
        assert f"DROP CONSTRAINT IF EXISTS {constraint}" in sql
        assert f"ADD CONSTRAINT {constraint} CHECK (pair IN ('EURUSD','GBPUSD'))" in sql
    assert "DELETE FROM" not in sql.upper()
    assert "TRUNCATE" not in sql.upper()
    assert "DROP TABLE" not in sql.upper()
