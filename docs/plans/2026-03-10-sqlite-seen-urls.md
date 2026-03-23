# SQLite seen_urls Migration Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace `seen_urls.json` with a local SQLite DB, add 180-day TTL, and silent-initialize new tickers.

**Architecture:** A `seen_urls.db` SQLite file replaces the local JSON. `monitor.py` loads all URLs into a memory set at cycle start, then batch-inserts new ones at the end. New tickers are silently pre-populated (no Telegram) on first encounter — both from `monitor.py` and the `/watchlist/add` web endpoint.

**Tech Stack:** Python built-in `sqlite3`, existing monitor.py, existing Flask/Dash app

---

### Task 1: 建立 sqlite_store.py helper module

**Files:**
- Create: `browser_research/sqlite_store.py`

**Step 1: Write the module**

```python
"""
sqlite_store.py — SQLite-backed seen_urls storage.
DB file: browser_research/seen_urls.db
Replaces seen_urls.json in monitor.py.
"""
import sqlite3
import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "seen_urls.db"
TTL_DAYS = 180


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")  # safe concurrent reads
    return con


def init_db() -> None:
    """Create table and indexes if not exist."""
    with _conn() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS seen_urls (
                url        TEXT PRIMARY KEY,
                ticker     TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_ticker ON seen_urls (ticker)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_created ON seen_urls (created_at)")


def load_all_seen() -> set:
    """Load all URLs seen within TTL_DAYS into a memory set."""
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=TTL_DAYS)).isoformat()
    with _conn() as con:
        rows = con.execute(
            "SELECT url FROM seen_urls WHERE created_at > ?", (cutoff,)
        ).fetchall()
    return {row[0] for row in rows}


def insert_urls(ticker: str, urls: list) -> None:
    """Batch insert new URLs for a ticker (ignore duplicates)."""
    if not urls:
        return
    now = datetime.datetime.utcnow().isoformat()
    rows = [(url, ticker, now) for url in urls]
    with _conn() as con:
        con.executemany(
            "INSERT OR IGNORE INTO seen_urls (url, ticker, created_at) VALUES (?, ?, ?)",
            rows,
        )


def ticker_is_initialized(ticker: str) -> bool:
    """Return True if ticker has any records in seen_urls."""
    with _conn() as con:
        row = con.execute(
            "SELECT 1 FROM seen_urls WHERE ticker = ? LIMIT 1", (ticker,)
        ).fetchone()
    return row is not None


def cleanup_old_urls() -> int:
    """Delete rows older than TTL_DAYS. Returns deleted count."""
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=TTL_DAYS)).isoformat()
    with _conn() as con:
        cur = con.execute("DELETE FROM seen_urls WHERE created_at < ?", (cutoff,))
    return cur.rowcount
```

**Step 2: Smoke test**

```bash
cd /home/ubuntu/browser_research && source venv/bin/activate
python3 -c "
from sqlite_store import init_db, load_all_seen, ticker_is_initialized
init_db()
seen = load_all_seen()
print('Loaded seen count:', len(seen))
print('ONDS initialized:', ticker_is_initialized('ONDS'))
print('DB file exists:', __import__('pathlib').Path('seen_urls.db').exists())
"
```
Expected:
```
Loaded seen count: 0
ONDS initialized: False
DB file exists: True
```

---

### Task 2: Migration script（seen_urls.json → SQLite）

**Files:**
- Create: `browser_research/migrate_seen_urls.py`

**Step 1: Write the script**

```python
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
Migrated 311 URLs → seen_urls.db
seen_urls.json → seen_urls.json.bak
```

**Step 3: Verify**

```bash
python3 -c "
from sqlite_store import load_all_seen, ticker_is_initialized
seen = load_all_seen()
print('Total seen:', len(seen))
for t in ['NVDA', 'ONDS', 'MSFT']:
    print(f'{t} initialized:', ticker_is_initialized(t))
"
```
Expected: `Total seen: 311`, all tickers `True`.

---

### Task 3: Rewrite monitor.py to use SQLite

**Files:**
- Modify: `browser_research/monitor.py`

**Step 1: Replace imports**

Remove:
```python
SEEN_URLS = BASE / "seen_urls.json"
```

Add after existing imports:
```python
from sqlite_store import init_db, load_all_seen, insert_urls, ticker_is_initialized, cleanup_old_urls
```

**Step 2: Rewrite `scan_news()` signature**

Old: `def scan_news(ticker: str, seen: dict, client) -> dict`
New: `def scan_news(ticker: str, all_seen: set, client) -> list`

```python
def scan_news(ticker: str, all_seen: set, client) -> list:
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

    # Silent init: first time seeing this ticker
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

    init_db()
    all_seen = load_all_seen()
    seen_filings = load_json(SEEN_FILINGS)
    if not isinstance(seen_filings, dict):
        seen_filings = {}

    client = make_llm_client("groq")
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    print(f"\n[{now}] 掃描 {len(watchlist)} 支股票：{', '.join(watchlist)}")

    for ticker in watchlist:
        new_urls = scan_news(ticker, all_seen, client)
        if new_urls:
            insert_urls(ticker, new_urls)
            all_seen.update(new_urls)
        seen_filings = scan_filings(ticker, seen_filings)

    save_json(SEEN_FILINGS, seen_filings)

    # Daily cleanup at 3AM
    if datetime.datetime.now().hour == 3:
        deleted = cleanup_old_urls()
        if deleted:
            print(f"  [cleanup] 清除 {deleted} 筆 180 天前記錄")

    print("  完成")
```

**Step 4: Test**

```bash
python3 monitor.py --once 2>&1 | tail -20
```
Expected: normal scan output, no errors, no notification flood.

---

### Task 4: Silent init in /watchlist/add

**Files:**
- Modify: `stockwatchlist/app.py`

**Step 1: Add import at top of file**

After existing imports, add:
```python
import sys as _sys
_sys.path.insert(0, str(Path(__file__).parent.parent / "browser_research"))
```

**Step 2: Add silent init in `watchlist_add` route**

Find the block after `save_portfolio(portfolio)` in `watchlist_add` and add:

```python
        # Silent init: pre-populate seen_urls so no notification flood
        try:
            from sqlite_store import init_db, ticker_is_initialized, insert_urls
            from scrape_news import fetch_finviz_news
            init_db()
            if not ticker_is_initialized(ticker):
                articles = fetch_finviz_news(ticker)
                urls = [a["url"] for a in articles]
                insert_urls(ticker, urls)
                print(f"[watchlist/add] {ticker} 初始化 {len(urls)} 篇")
        except Exception as e:
            print(f"[watchlist/add] 初始化失敗（非致命）：{e}")
```

**Step 3: Test**
Add a new ticker via web UI at `http://SERVER:8050/watchlist`.
Check monitor log: should see `[init]` line, no Telegram flood.

---

### Task 5: Restart monitor + final check

**Step 1: Kill current monitor and restart**

```bash
kill $(ps aux | grep "python.*monitor.py" | grep -v grep | awk '{print $2}') 2>/dev/null
sleep 1
cd /home/ubuntu/browser_research
source venv/bin/activate
nohup python -u monitor.py >> logs/monitor.log 2>&1 &
echo "PID: $!"
```

**Step 2: Verify clean startup**

```bash
sleep 5 && tail -20 logs/monitor.log
```
Expected: normal scan, no errors.

**Step 3: Verify DB**

```bash
python3 -c "
from sqlite_store import load_all_seen
seen = load_all_seen()
print('Total seen in DB:', len(seen))
"
```

**Step 4: Commit**

```bash
cd /home/ubuntu/browser_research
git add sqlite_store.py migrate_seen_urls.py docs/plans/2026-03-10-sqlite-seen-urls.md
git commit -m "feat: replace seen_urls.json with SQLite, add 180-day TTL and silent ticker init"
```
