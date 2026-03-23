# Design: Supabase seen_urls + Silent Ticker Initialization

Date: 2026-03-10

## Problem

1. `seen_urls.json` stores per-ticker URL lists with a `[-200:]` limit — insufficient for 30+ tickers with 180-day retention.
2. Adding a new ticker floods Telegram with up to 100 historical notifications.

## Design

### Storage: Supabase (PostgreSQL)

Replace `seen_urls.json` with a Supabase table:

```sql
CREATE TABLE seen_urls (
  url        TEXT PRIMARY KEY,
  ticker     TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX seen_urls_ticker_idx ON seen_urls (ticker);
CREATE INDEX seen_urls_created_idx ON seen_urls (created_at);
```

**Access pattern per `run_once()` cycle:**
1. `SELECT url FROM seen_urls WHERE created_at > NOW() - INTERVAL '180 days'` → load into memory set
2. Compare in-memory (same logic as today)
3. Batch `INSERT` new URLs at end of cycle
4. Daily cleanup: `DELETE FROM seen_urls WHERE created_at < NOW() - INTERVAL '180 days'`

**Scale estimate:** 30 tickers × 10 articles/day × 180 days = 54,000 rows → well within Supabase free tier (500MB).

**Fallback:** If Supabase is unreachable, skip the cycle and log a warning (do not send notifications).

### Silent Ticker Initialization

**Trigger A — monitor.py auto-detect:**
At the start of `scan_news()`, check if the ticker has any existing records in Supabase. If zero records found, fetch Finviz articles and insert all URLs with `silent=True` (no Telegram, no daily_log entry). Log `[init] {ticker} 初始化 {n} 篇`.

**Trigger B — Watchlist web (/watchlist/add):**
After saving to `portfolio.json`, immediately fetch Finviz news for the new ticker and insert all URLs into Supabase silently. Show a brief status message in the UI.

Both triggers check the same condition (zero Supabase records for ticker) so duplicate initialization is safe.

### Migration

On first run after deployment:
- Read existing `seen_urls.json`
- Bulk insert all entries into Supabase with `created_at = NOW()`
- Rename `seen_urls.json` → `seen_urls.json.bak`

## Environment Variables Required

```
SUPABASE_URL=https://xxx.supabase.co
SUPABASE_KEY=service_role_key
```

## Files Changed

| File | Change |
|------|--------|
| `monitor.py` | Replace JSON read/write with Supabase client; add silent init in `scan_news()` |
| `stockwatchlist/app.py` | `/watchlist/add` triggers silent init after save |
| `.env` | Add `SUPABASE_URL`, `SUPABASE_KEY` |
| `requirements.txt` | Add `supabase` |
| `seen_urls.json` | Migrated → renamed to `.bak` |
