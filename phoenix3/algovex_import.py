"""Algovex point-in-time macro archive importer for PHOENIX 3.

Requires ALGOVEX_API_KEY in the environment. Never writes credentials to disk.
The importer rejects revised/non-PIT release rows and writes normalized,
hashed CSV archives for the research-only training pipeline.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd

BASE_URL = "https://algovex.ai/api/macro/v1"
COUNTRY_CURRENCY = {
    "US": "USD", "USA": "USD", "UNITED STATES": "USD",
    "EZ": "EUR", "EURO AREA": "EUR", "EUROZONE": "EUR",
    "GB": "GBP", "UK": "GBP", "UNITED KINGDOM": "GBP",
}


def _records(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        data = payload.get("data", payload.get("results", []))
        if isinstance(data, list):
            return data
    raise ValueError("Unexpected Algovex response schema: expected a data array")


def _currency(value):
    key = str(value or "").strip().upper()
    if key not in COUNTRY_CURRENCY:
        raise ValueError(f"Unsupported or unmapped Algovex country: {value!r}")
    return COUNTRY_CURRENCY[key]


def _number(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"[^0-9eE+\-.]", "", str(value).replace(",", ""))
    try:
        return float(text)
    except ValueError:
        return None


def _hash(record):
    raw = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class AlgovexClient:
    def __init__(self, api_key=None, timeout=30, retries=3):
        self.api_key = (api_key or os.environ.get("ALGOVEX_API_KEY", "")).strip()
        if not self.api_key:
            raise RuntimeError("Set ALGOVEX_API_KEY in the environment; never commit or paste it into source code.")
        self.timeout = timeout
        self.retries = retries

    def get(self, endpoint, params=None):
        query = "?" + urlencode(params or {}) if params else ""
        request = Request(
            BASE_URL + endpoint + query,
            headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
        )
        for attempt in range(self.retries):
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                    return payload
            except HTTPError as exc:
                if exc.code == 429 and attempt + 1 < self.retries:
                    time.sleep(min(60, int(exc.headers.get("Retry-After", 5))))
                    continue
                if exc.code in (401, 403):
                    raise RuntimeError(f"Algovex authentication/plan access failed (HTTP {exc.code}); no data imported.") from exc
                raise RuntimeError(f"Algovex API request failed (HTTP {exc.code}) for {endpoint}") from exc
            except (URLError, TimeoutError, json.JSONDecodeError) as exc:
                if attempt + 1 >= self.retries:
                    raise RuntimeError(f"Algovex request failed for {endpoint}: {type(exc).__name__}") from exc
                time.sleep(2 ** attempt)
        raise RuntimeError("Algovex request retries exhausted")


def _normalise_releases(records, retrieved_at):
    rows = []
    rejected = {"not_point_in_time": 0, "missing_actual_or_consensus": 0, "missing_timestamps": 0}
    for row in records:
        if row.get("point_in_time") is not True:
            rejected["not_point_in_time"] += 1
            continue
        actual, consensus = _number(row.get("actual")), _number(row.get("consensus"))
        if actual is None or consensus is None:
            rejected["missing_actual_or_consensus"] += 1
            continue
        scheduled = row.get("scheduled_at") or row.get("release_date")
        first_seen = row.get("first_seen_at")
        if not scheduled or not first_seen:
            rejected["missing_timestamps"] += 1
            continue
        scheduled_ts = pd.to_datetime(scheduled, utc=True, errors="coerce")
        first_seen_ts = pd.to_datetime(first_seen, utc=True, errors="coerce")
        if pd.isna(scheduled_ts) or pd.isna(first_seen_ts) or first_seen_ts < scheduled_ts:
            rejected["missing_timestamps"] += 1
            continue
        country = row.get("country") or row.get("country_code")
        indicator = row.get("indicator") or row.get("code") or row.get("name")
        if not indicator:
            continue
        previous = _number(row.get("previous_revised"))
        if previous is None:
            previous = _number(row.get("previous"))
        rows.append({
            "timestamp": scheduled_ts.isoformat(),
            "released_at_utc": scheduled_ts.isoformat(),
            "actual_available_at_utc": first_seen_ts.isoformat(),
            # Provider methodology freezes economist consensus 10 minutes
            # before scheduled release; this is the snapshot time in its PIT feed.
            "consensus_snapshot_at_utc": (scheduled_ts - pd.Timedelta(minutes=10)).isoformat(),
            "retrieved_at_utc": retrieved_at,
            "currency": _currency(country),
            "indicator": str(indicator),
            "actual": actual,
            "consensus": consensus,
            "previous": previous,
            "point_in_time": True,
            "history_source": row.get("history_source", "provider_first_print"),
            "provider": "ALGOVEX",
            "raw_record_hash": _hash(row),
        })
    return pd.DataFrame(rows), rejected


def _normalise_calendar(records):
    rows = []
    for row in records:
        scheduled = row.get("scheduled_at") or row.get("date") or row.get("release_date")
        observed = row.get("observed_at") or row.get("first_seen_at") or row.get("created_at")
        if not scheduled or not observed:
            continue
        scheduled_ts = pd.to_datetime(scheduled, utc=True, errors="coerce")
        observed_ts = pd.to_datetime(observed, utc=True, errors="coerce")
        if pd.isna(scheduled_ts) or pd.isna(observed_ts) or observed_ts > scheduled_ts:
            continue
        importance = _number(row.get("importance"))
        if importance is None:
            continue
        rows.append({
            "timestamp": scheduled_ts.isoformat(),
            "observed_at_utc": observed_ts.isoformat(),
            "currency": _currency(row.get("country") or row.get("country_code")),
            "importance": importance,
            "provider": "ALGOVEX",
            "raw_record_hash": _hash(row),
        })
    return pd.DataFrame(rows)


def _normalise_policy_rates(records):
    rows = []
    for row in records:
        currency = row.get("currency")
        if not currency:
            currency = _currency(row.get("country") or row.get("country_code"))
        date = row.get("date") or row.get("effective_at") or row.get("decision_date")
        rate = _number(row.get("rate") or row.get("policy_rate"))
        if not date or rate is None:
            continue
        ts = pd.to_datetime(date, utc=True, errors="coerce")
        if pd.isna(ts):
            continue
        available = row.get("available_at") or row.get("first_seen_at") or ts.isoformat()
        available_ts = pd.to_datetime(available, utc=True, errors="coerce")
        if pd.isna(available_ts) or available_ts < ts:
            continue
        rows.append({
            "timestamp": ts.isoformat(),
            "available_at_utc": available_ts.isoformat(),
            "currency": str(currency).upper(),
            "policy_rate": rate,
            "provider": "ALGOVEX",
            "raw_record_hash": _hash(row),
        })
    return pd.DataFrame(rows)


def import_pair_archives(pair, start, end, output_dir, client=None):
    if pair not in ("EURUSD", "GBPUSD"):
        raise ValueError("Only EURUSD and GBPUSD are supported")
    client = client or AlgovexClient()
    currencies = ("EUR", "USD") if pair == "EURUSD" else ("GBP", "USD")
    country_codes = {"EUR": "EZ", "USD": "US", "GBP": "GB"}
    countries = ",".join(country_codes[c] for c in currencies)

    indicator_payload = client.get("/indicators/", {"country": countries})
    indicators = _records(indicator_payload)
    allowed_categories = {"inflation", "labor", "growth", "sentiment", "central_bank"}
    chosen = []
    for currency in currencies:
        country = country_codes[currency]
        candidates = [
            x for x in indicators
            if str(x.get("country", "")).upper() == country
            and str(x.get("category", "")).lower() in allowed_categories
            and x.get("code")
        ]
        candidates.sort(key=lambda x: _number(x.get("importance")) or 0, reverse=True)
        chosen.extend(x["code"] for x in candidates[:8])
    codes = list(dict.fromkeys(chosen))
    if len(codes) < 6:
        raise RuntimeError(f"Algovex returned too few relevant indicators for {pair}: {len(codes)}")
    release_payload = client.get("/releases/", {
        "indicator": ",".join(codes), "start": start, "end": end,
        "kind": "initial", "limit": 1000,
    })
    retrieved_at = datetime.now(timezone.utc).isoformat()
    release_frame, rejected = _normalise_releases(_records(release_payload), retrieved_at)
    if release_frame.empty:
        raise RuntimeError(f"No verified point-in-time release records returned for {pair}; rejected={rejected}")

    calendar_payload = client.get("/calendar/", {
        "start": start, "end": end, "country": countries,
    })
    calendar_frame = _normalise_calendar(_records(calendar_payload))

    banks_payload = client.get("/central-banks/")
    banks = _records(banks_payload)
    rate_records = []
    for bank in banks:
        bank_country = str(bank.get("country") or bank.get("country_code") or "").upper()
        bank_code = bank.get("code")
        if not bank_code or bank_country not in COUNTRY_CURRENCY:
            continue
        if COUNTRY_CURRENCY[bank_country] not in currencies:
            continue
        detail = client.get(f"/central-banks/{bank_code}/", {"start": start})
        detail_data = detail.get("data", detail) if isinstance(detail, dict) else detail
        decisions = detail_data.get("decisions", []) if isinstance(detail_data, dict) else []
        rate_records.extend({**decision, "country": bank_country} for decision in decisions)
    rates_frame = _normalise_policy_rates(rate_records)

    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    frames = {
        "releases": release_frame,
        "policy_rates": rates_frame,
        "calendar": calendar_frame,
    }
    for name, frame in frames.items():
        if frame.empty:
            raise RuntimeError(f"{pair}: provider returned no usable {name} data")
        frame.to_csv(root / f"{pair}_{name}.csv", index=False)
    return {
        "pair": pair,
        "indicator_codes": codes,
        "release_rows": len(release_frame),
        "policy_rate_rows": len(rates_frame),
        "calendar_rows": len(calendar_frame),
        "rejected_release_rows": rejected,
        "output_dir": str(root),
        "warning": "Provider schema/coverage must be inspected and strict PIT training admission checks must pass before model fitting.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pairs", nargs="+", choices=("EURUSD", "GBPUSD"), default=("EURUSD", "GBPUSD"))
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", default=datetime.now(timezone.utc).date().isoformat())
    parser.add_argument("--output", default="macro_archive")
    args = parser.parse_args()
    for pair in args.pairs:
        print(json.dumps(import_pair_archives(pair, args.start, args.end, args.output), indent=2))


if __name__ == "__main__":
    main()
