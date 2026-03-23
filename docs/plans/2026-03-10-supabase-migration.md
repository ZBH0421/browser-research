# Supabase seen_urls Migration Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace `seen_urls.json` with Supabase PostgreSQL, add 180-day TTL, and silent-initialize new tickers.

**Architecture:** A `seen_urls` Supabase table replaces the local JSON file. `monitor.py` loads all URLs into a memory set at cycle start, then batch-inserts new ones at the end. New tickers are silently pre-populated (no Telegram) on first encounter — both from `monitor.py` and from the `/watchlist/add` web endpoint.

**Tech Stack:** Python `supabase` SDK, Supabase PostgreSQL, existing Flask/Dash app, existing monitor.py

---

### Task 1: Supabase table setup

**Files:**
- Create: `browser_research/docs/supabase_setup.sql`

**Step 1: Create the SQL file**

```sql
-- Run this in Supabase SQL Editor
CREATE TABLE IF NOT EXISTS seen_urls (
  url        TEXT PRIMARY KEY,
  ticker     TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS seen_urls_ticker_idx ON seen_urls (ticker);
CREATE INDEX IF NOT EXISTS seen_urls_created_idx ON seen_urls (created_at);
```

**Step 2: Run in Supabase dashboard**
Go to Supabase → SQL Editor → paste and run.

**Step 3: Add credentials to .env**

```
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your-service-role-key
```

**Step 4: Install SDK**

```bash
cd /home/ubuntu/browser_research
source venv/bin/activate
pip install supabase
echo "supabase" >> requirements.txt
```

**Step 5: Verify connection**

```bash
python3 -c "
import os; from dotenv import load_dotenv; load_dotenv()
from supabase import create_client
sb = create_client(os.getenv('SUPABASE_URL'), os.getenv('SUPABASE_KEY'))
result = sb.table('seen_urls').select('url').limit(1).execute()
print('Connected OK, rows:', len(result.data))
"
```
Expected: `Connected OK, rows: 0`

---

### Task 2: Create supabase_store.py helper module

**Files:**
- Create: `browser_research/supabase_store.py`

**Step 1: Write the module**

```python
"""
supabase_store.py — Supabase-backed seen_urls storage.
Replaces seen_urls.json read/write in monitor.py.
"""
import os
import datetime
from dotenv import load_dotenv

load_dotenv()

_client = None

def _get_client():
    global _client
    if _client is None:
        from supabase import create_client
        _client = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY"))
    return _client


def load_all_seen() -> set[str]:
    """Load all URLs seen in the last 180 days into a memory set."""
    try:
        sb = _get_client()
        cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=180)).isoformat()
        result = sb.table("seen_urls").select("url").gte("created_at", cutoff).execute()
        return {row["url"] for row in result.data}
    except Exception as e:
        print(f"[supabase] load_all_seen 失敗：{e}")
        raise


def insert_urls(ticker: str, urls: list[str]) -> None:
    """Batch insert new URLs for a ticker."""
    if not urls:
        return
    try:
        sb = _get_client()
        now = datetime.datetime.utcnow().isoformat()
        rows = [{"url": u, "ticker": ticker, "created_at": now} for u in urls]
        sb.table("seen_urls").upsert(rows, on_conflict="url").execute()
    except Exception as e:
        print(f"[supabase] insert_urls 失敗：{e}")
        raise


def ticker_is_initialized(ticker: str) -> bool:
    """Return True if ticker has any records in seen_urls."""
    try:
        sb = _get_client()
        result = sb.table("seen_urls").select("url").eq("ticker", ticker).limit(1).execute()
        return len(result.data) > 0
    except Exception as e:
        print(f"[supabase] ticker_is_initialized 失敗：{e}")
        return False


def cleanup_old_urls() -> int:
    """Delete rows older than 180 days. Returns deleted count."""
    try:
        sb = _get_client()
        cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=180)).isoformat()
        result = sb.table("seen_urls").delete().lt("created_at", cutoff).execute()
        return len(result.data)
    except Exception as e:
        print(f"[supabase] cleanup 失敗：{e}")
        return 0
```

**Step 2: Smoke test**

```bash
python3 -c "
from supabase_store import load_all_seen, ticker_is_initialized
seen = load_all_seen()
print('Loaded seen count:', len(seen))
print('ONDS initialized:', ticker_is_initialized('ONDS'))
"
```
Expected: `Loaded seen count: 0`, `ONDS initialized: False`

---

### Task 3: Migration script

**Files:**
- Create: `browser_research/migrate_seen_urls.py`

**Step 1: Write the script**

```python
"""
migrate_seen_urls.py — One-time migration from seen_urls.json to Supabase.
Run once, then seen_urls.json is renamed to seen_urls.json.bak.
"""
import json
from pathlib import Path
from supabase_store import insert_urls

SEEN_PATH = Path(__file__).parent / "seen_urls.json"

if not SEEN_PATH.exists():
    print("seen_urls.json not found, nothing to migrate.")
    exit(0)

data = json.loads(SEEN_PATH.read_text())
total = 0
for ticker, urls in data.items():
    print(f"  Migrating {ticker}: {len(urls)} URLs...")
    insert_urls(ticker, urls)
    total += len(urls)

bak_path = SEEN_PATH.with_suffix(".json.bak")
SEEN_PATH.rename(bak_path)
print(f"\nMigrated {total} URLs. seen_urls.json → {bak_path.name}")
```

**Step 2: Run migration**

```bash
python3 migrate_seen_urls.py
```
Expected:
```
  Migrating NVDA: 100 URLs...
  Migrating ONDS: 100 URLs...
  Migrating MSFT: 111 URLs...
Migrated 311 URLs. seen_urls.json → seen_urls.json.bak
```

**Step 3: Verify in Supabase dashboard**
Check table has 311 rows.

---

### Task 4: Rewrite monitor.py to use Supabase

**Files:**
- Modify: `browser_research/monitor.py`

**Step 1: Replace imports and constants**

Remove:
```python
SEEN_URLS = BASE / "seen_urls.json"
```

Add at top:
```python
from supabase_store import load_all_seen, insert_urls, ticker_is_initialized, cleanup_old_urls
```

**Step 2: Rewrite `scan_news()` signature and logic**

Old signature: `def scan_news(ticker: str, seen: dict, client) -> dict`
New signature: `def scan_news(ticker: str, all_seen: set, client) -> list[str]`

```python
def scan_news(ticker: str, all_seen: set, client) -> list[str]:
    """掃描 Finviz 新文章，分析後推 Telegram。回傳本次新增的 URL list。"""
    import scrape_news as sn
    fetch_news = getattr(sn, "fetch_finviz_news", None)
    fetch_content = getattr(sn, "fetch_article", None)

    if not fetch_news:
        print(f"  [news] scrape_news.py 缺少 fetch_finviz_news 函式")
        return []

    try:
        articles = fetch_news(ticker)
    except Exception as e:
        print(f"  [news] {ticker} 抓取失敗：{e}")
        return []

    # Silent init: ticker has no records in Supabase
    if not ticker_is_initialized(ticker):
        urls = [a["url"] for a in articles]
        insert_urls(ticker, urls)
        print(f"  [init] {ticker} 初始化 {len(urls)} 篇（靜默，不發通知）")
        return urls

    new_articles = [a for a in articles if a["url"] not in all_seen]
    if not new_articles:
        return []

    print(f"  [news] {ticker} 發現 {len(new_articles)} 篇新文章")
    new_urls = []

    for article in new_articles:
        if fetch_content:
            try:
                result_content = fetch_content(article["url"])
                article["content"] = result_content[0] if isinstance(result_content, tuple) else result_content
            except Exception:
                article["content"] = ""

        if not article.get("content") or "PAYWALL" in str(article.get("content", "")):
            msg = format_news_line(
                ticker=ticker,
                title=article["title"],
                sentiment="neutral",
                reason="文章內容無法讀取（paywall 或連線失敗），請自行查看連結。",
                url=article["url"],
                date=article.get("datetime_str", ""),
            )
            send_telegram(msg)
            log_daily({
                "type": "news", "ticker": ticker,
                "title": article["title"], "sentiment": "neutral",
                "reason": "paywall/unavailable", "url": article["url"],
                "date": article.get("datetime_str", ""),
            })
            new_urls.append(article["url"])
            continue

        try:
            result = tag_article(client, "groq", ticker, article)
            time.sleep(12)
        except Exception as e:
            print(f"    [analyze] 失敗：{e}")
            new_urls.append(article["url"])
            continue

        msg = format_news_line(
            ticker=ticker,
            title=article["title"],
            sentiment=result["sentiment"],
            reason=result["reason"],
            url=article["url"],
            date=article.get("datetime_str", ""),
        )
        send_telegram(msg)
        log_daily({
            "type": "news", "ticker": ticker,
            "title": article["title"], "sentiment": result["sentiment"],
            "reason": result["reason"], "url": article["url"],
            "date": article.get("datetime_str", ""),
        })
        new_urls.append(article["url"])

    return new_urls
```

**Step 3: Rewrite `run_once()`**

```python
def run_once():
    portfolio = json.loads(WATCHLIST.read_text()) if WATCHLIST.exists() else []
    watchlist = [h["ticker"] for h in portfolio]

    if not watchlist:
        print("  watchlist 空白，請確認 ../stockwatchlist/portfolio.json")
        return

    try:
        all_seen = load_all_seen()
    except Exception as e:
        print(f"[error] Supabase 無法連線，跳過本次掃描：{e}")
        return

    seen_filings = load_json(SEEN_FILINGS)
    if not isinstance(seen_filings, dict):
        seen_filings = {}

    client = make_llm_client("groq")

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    print(f"\n[{now}] 掃描 {len(watchlist)} 支股票：{', '.join(watchlist)}")

    all_new_urls: dict[str, list[str]] = {}
    for ticker in watchlist:
        new_urls = scan_news(ticker, all_seen, client)
        if new_urls:
            all_new_urls[ticker] = new_urls
            all_seen.update(new_urls)  # prevent cross-ticker dupes within same cycle
        seen_filings = scan_filings(ticker, seen_filings)

    # Batch insert all new URLs
    for ticker, urls in all_new_urls.items():
        insert_urls(ticker, urls)

    save_json(SEEN_FILINGS, seen_filings)

    # Daily cleanup (run once per day roughly, check hour)
    if datetime.datetime.now().hour == 3:
        deleted = cleanup_old_urls()
        if deleted:
            print(f"  [cleanup] 清除 {deleted} 筆 180 天前記錄")

    print("  完成")
```

**Step 4: Test with --once**

```bash
python3 monitor.py --once
```
Expected: scans without error, no flood of notifications.

---

### Task 5: Silent init in /watchlist/add

**Files:**
- Modify: `stockwatchlist/app.py`

**Step 1: Add silent init call after save_portfolio**

Find the `watchlist_add` route and add after `save_portfolio(portfolio)`:

```python
# Silent init new ticker in Supabase
import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "browser_research"))
try:
    from supabase_store import ticker_is_initialized, insert_urls
    from scrape_news import fetch_finviz_news
    if not ticker_is_initialized(ticker):
        articles = fetch_finviz_news(ticker)
        urls = [a["url"] for a in articles]
        insert_urls(ticker, urls)
        print(f"[watchlist/add] {ticker} 初始化 {len(urls)} 篇")
except Exception as e:
    print(f"[watchlist/add] 初始化失敗（非致命）：{e}")
```

**Step 2: Test by adding a new ticker via web UI**
Add a new ticker → check no Telegram flood → check Supabase table has new rows.

---

### Task 6: Final verification

**Step 1: Check monitor runs cleanly**
```bash
tail -f logs/monitor.log
```
Look for normal scan output, no errors.

**Step 2: Verify seen_urls.json.bak exists, seen_urls.json gone**
```bash
ls -la seen_urls.json* 2>/dev/null
```

**Step 3: Commit**
```bash
cd /home/ubuntu/browser_research
git add supabase_store.py migrate_seen_urls.py requirements.txt docs/
git commit -m "feat: replace seen_urls.json with Supabase, add silent ticker init"
```
