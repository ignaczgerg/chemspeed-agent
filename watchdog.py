# #!/usr/bin/env python3
"""
```
TABLE_NAME=multi_reactions python watchdog.py          # env-var
# or leave unset to default to "reactions"
```
"""
import os
import time
import sqlite3
import requests

# === CONFIGURATION ===
DB_PATH = "chemspeed.db"

# --- pick the table in a single, safe place ---
TABLE_NAME = os.getenv("TABLE_NAME", "multi_reactions")
ALLOWED = {"reactions", "multi_reactions"}
if TABLE_NAME not in ALLOWED:
    raise ValueError(f"Unknown TABLE_NAME {TABLE_NAME!r}; must be one of {sorted(ALLOWED)}")

API_BASE_URL = "http://10.79.58.21:8000"
OPTIMIZE_ENDPOINT = f"{API_BASE_URL}/run_gp_optimization?table={TABLE_NAME}"
SEND_TOP_ENDPOINT = f"{API_BASE_URL}/send_top_endpoint?table={TABLE_NAME}"

POLL_INTERVAL = 10   # seconds between status checks
AFTER_OPTIMIZE_WAIT = 600   # seconds after run_gp_optimization
AFTER_SEND_WAIT = 10   # seconds after send_top_endpoint


def get_last_status():
    """Return the Status of the highest-ReactionID row, or None if no rows."""
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    cur = conn.cursor()
    cur.execute(f"SELECT Status FROM {TABLE_NAME} ORDER BY ReactionID DESC LIMIT 1;")
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None


def trigger_run_gp():
    """Call the /run_gp_optimization endpoint (table name already baked in)."""
    resp = requests.post(OPTIMIZE_ENDPOINT, json={}, timeout=10)
    resp.raise_for_status()
    return resp.json()


def trigger_send_top():
    """Call the /send_top_endpoint endpoint (table name already baked in)."""
    resp = requests.post(SEND_TOP_ENDPOINT, timeout=10)
    resp.raise_for_status()
    return resp.json()


def main_loop():
    print(f"Starting auto-loop monitor… (TABLE={TABLE_NAME})")
    while True:
        status = get_last_status()
        if status == "Finished":
            try:
                print(f"[+] Detected Finished. Triggering GP optimization…")
                result1 = trigger_run_gp()
                print("[+]/run_gp_optimization returned:", result1)
            except Exception as e:
                print("[ ] run_gp_optimization failed:", e)

            time.sleep(AFTER_OPTIMIZE_WAIT)

            try:
                print("[+] Triggering send_top_endpoint…")
                result2 = trigger_send_top()
                print("[+]/send_top_endpoint returned:", result2)
            except Exception as e:
                print("[ ] send_top_endpoint failed:", e)

            time.sleep(AFTER_SEND_WAIT)
        else:
            print(f"[ ] Last status = {status!r}; retrying in {POLL_INTERVAL}s…")
            time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main_loop()
