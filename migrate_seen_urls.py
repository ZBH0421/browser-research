"""
migrate_seen_urls.py — One-time migration from seen_urls.json to SQLite.
Run once; seen_urls.json is renamed to seen_urls.json.bak afterward.
"""
from pathlib import Path
import json
from sqlite_store import init_db, insert_urls

SEEN_PATH = Path(__file__).parent / "seen_urls.json"

if not SEEN_PATH.exists():
    print("seen_urls.json not found, nothing to migrate.")
    exit(0)

init_db()
data = json.loads(SEEN_PATH.read_text())
total = 0
for ticker, urls in data.items():
    print(f"  Migrating {ticker}: {len(urls)} URLs...")
    insert_urls(ticker, urls)
    total += len(urls)

bak = SEEN_PATH.with_suffix(".json.bak")
SEEN_PATH.rename(bak)
print(f"\nMigrated {total} URLs → seen_urls.db")
print(f"seen_urls.json → {bak.name}")
