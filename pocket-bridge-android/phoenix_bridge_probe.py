#!/usr/bin/env python3
"""Read-only diagnostic client for PHOENIX POCKET BRIDGE on the same Android phone."""
import json
import time
import urllib.request

BASE = "http://127.0.0.1:8765"

def get(path):
    with urllib.request.urlopen(BASE + path, timeout=3) as response:
        return json.loads(response.read().decode("utf-8"))

if __name__ == "__main__":
    print("PHOENIX POCKET BRIDGE — read-only diagnostic")
    last_id = 0
    while True:
        try:
            health = get("/health")
            print("\nHEALTH:", json.dumps(health, separators=(",", ":")))
            result = get("/events?after=" + str(last_id))
            for event in result.get("events", []):
                last_id = max(last_id, int(event.get("id", 0)))
                kind = event.get("type", "event")
                if kind in ("updateStream", "updateHistoryNewFast", "binary_header", "binary_attachment", "auth_confirmed"):
                    print(kind + ": " + json.dumps(event.get("data", {}), separators=(",", ":"))[:1200])
            time.sleep(1)
        except KeyboardInterrupt:
            print("Stopped.")
            break
        except Exception as exc:
            print("Bridge not reachable:", str(exc))
            time.sleep(2)
