# News Scraper Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Scrape Finviz news articles for each portfolio ticker and save title + date + full text to TXT for human review, no LLM needed.

**Architecture:** `scrape_news.py` reads tickers from portfolio.json → fetches Finviz page → parses news table → fetches each article (requests first, playwright fallback) → writes per-ticker TXT.

**Tech Stack:** `requests`, `beautifulsoup4`, `playwright` (all already installed in venv)

---

### Task 1: Create output dir and script skeleton

**Files:**
- Create: `browser_research/scrape_news.py`
- Create: `browser_research/output/.gitkeep`

**Step 1: Create output directory**

```bash
mkdir -p /Users/ph/browser_research/output
touch /Users/ph/browser_research/output/.gitkeep
```

**Step 2: Create `scrape_news.py` skeleton**

```python
"""
scrape_news.py — Scrape Finviz news for portfolio tickers, save to TXT.
No LLM required.

Usage:
    python scrape_news.py            # all tickers from portfolio.json
    python scrape_news.py AAPL TSLA  # specific tickers
"""
import sys
import json
import datetime
from pathlib import Path

PORTFOLIO_PATH = Path(__file__).parent.parent / "stock_watchlist" / "portfolio.json"
OUTPUT_DIR = Path(__file__).parent / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

PAYWALL_MIN_CHARS = 200  # below this → treat as paywall/unavailable


def load_tickers(args: list[str]) -> list[str]:
    if args:
        return [t.upper() for t in args]
    with open(PORTFOLIO_PATH) as f:
        portfolio = json.load(f)
    return [item["ticker"] for item in portfolio]


if __name__ == "__main__":
    tickers = load_tickers(sys.argv[1:])
    print(f"Tickers: {', '.join(tickers)}")
```

**Step 3: Run to confirm no import errors**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python scrape_news.py AAPL
```

Expected: `Tickers: AAPL`

**Step 4: Commit**

```bash
cd /Users/ph/browser_research
git add scrape_news.py output/.gitkeep
git commit -m "feat: scaffold scrape_news.py with output dir"
```

---

### Task 2: Finviz news table parser

**Files:**
- Modify: `browser_research/scrape_news.py`

**Step 1: Add `fetch_finviz_news(ticker)` function**

Add after the `HEADERS` block:

```python
import requests
from bs4 import BeautifulSoup


def fetch_finviz_news(ticker: str) -> list[dict]:
    """
    Returns list of {title, url, datetime_str} from Finviz news table.
    datetime_str may be time-only if same-day row (Finviz omits date).
    """
    url = f"https://finviz.com/quote.ashx?t={ticker}"
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    table = soup.find("table", id="news-table")
    if not table:
        print(f"  [!] No news table found for {ticker}")
        return []

    articles = []
    last_date = ""
    for row in table.find_all("tr"):
        cells = row.find_all("td")
        if len(cells) < 2:
            continue

        date_cell = cells[0].text.strip()
        # Finviz: first column is "Mar-03-26 10:30AM" or just "10:30AM" for same-day rows
        if " " in date_cell:
            last_date, time_str = date_cell.split(" ", 1)
        else:
            time_str = date_cell

        datetime_str = f"{last_date} {time_str}".strip()

        link = cells[1].find("a")
        if not link:
            continue

        articles.append({
            "title": link.text.strip(),
            "url": link["href"],
            "datetime_str": datetime_str,
        })

    return articles
```

**Step 2: Add quick test call at bottom of `__main__`**

Replace the last two lines of `__main__` with:

```python
if __name__ == "__main__":
    tickers = load_tickers(sys.argv[1:])
    print(f"Tickers: {', '.join(tickers)}")
    for ticker in tickers:
        print(f"\n--- {ticker} ---")
        articles = fetch_finviz_news(ticker)
        for a in articles[:3]:  # preview first 3
            print(f"  [{a['datetime_str']}] {a['title']}")
            print(f"    {a['url']}")
```

**Step 3: Run and verify news list is returned**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python scrape_news.py AAPL
```

Expected: list of titles with dates and URLs printed.

**Step 4: Commit**

```bash
git add scrape_news.py
git commit -m "feat: parse Finviz news table for ticker"
```

---

### Task 3: Article content fetcher (requests first)

**Files:**
- Modify: `browser_research/scrape_news.py`

**Step 1: Add `fetch_article_requests(url)` function**

```python
def fetch_article_requests(url: str) -> str | None:
    """
    Fetch article text via requests. Returns None if paywall/insufficient content.
    """
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        print(f"    [requests error] {e}")
        return None

    soup = BeautifulSoup(resp.text, "html.parser")

    # Remove nav, footer, ads, scripts
    for tag in soup(["script", "style", "nav", "footer", "aside", "header"]):
        tag.decompose()

    # Try article tag first, fallback to body
    article = soup.find("article") or soup.find("main") or soup.body
    if not article:
        return None

    text = " ".join(article.get_text(separator="\n").split())
    if len(text) < PAYWALL_MIN_CHARS:
        return None
    return text
```

**Step 2: Wire it into `__main__` for a quick preview test**

Update the preview loop:

```python
    for a in articles[:2]:
        print(f"\n  [{a['datetime_str']}] {a['title']}")
        print(f"    {a['url']}")
        text = fetch_article_requests(a["url"])
        if text:
            print(f"    [OK] {len(text)} chars — {text[:120]}...")
        else:
            print(f"    [PAYWALL/FAIL]")
```

**Step 3: Run and verify some articles return text**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python scrape_news.py AAPL
```

Expected: some articles show `[OK] NNN chars`, some show `[PAYWALL/FAIL]`.

**Step 4: Commit**

```bash
git add scrape_news.py
git commit -m "feat: fetch article content via requests with paywall detection"
```

---

### Task 4: Playwright fallback for paywalled articles

**Files:**
- Modify: `browser_research/scrape_news.py`

**Step 1: Verify playwright browser is installed**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && playwright install chromium 2>&1 | tail -5
```

**Step 2: Add `fetch_article_playwright(url)` function**

```python
from playwright.sync_api import sync_playwright


def fetch_article_playwright(url: str) -> str | None:
    """
    Fetch article text via headless Chromium. Returns None if still insufficient.
    """
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(
                user_agent=HEADERS["User-Agent"],
                extra_http_headers={"Accept-Language": HEADERS["Accept-Language"]},
            )
            page.goto(url, timeout=20000, wait_until="domcontentloaded")
            page.wait_for_timeout(2000)  # let JS render

            # Remove noise elements
            page.evaluate("""
                ['script','style','nav','footer','aside','header'].forEach(tag => {
                    document.querySelectorAll(tag).forEach(el => el.remove());
                });
            """)

            text = page.inner_text("article, main, body")
            browser.close()

        text = " ".join(text.split())
        if len(text) < PAYWALL_MIN_CHARS:
            return None
        return text
    except Exception as e:
        print(f"    [playwright error] {e}")
        return None
```

**Step 3: Add `fetch_article(url)` dispatcher**

```python
def fetch_article(url: str) -> tuple[str, str]:
    """
    Returns (text, method) where method is 'requests', 'playwright', or 'unavailable'.
    """
    text = fetch_article_requests(url)
    if text:
        return text, "requests"

    print(f"    [!] requests failed, trying playwright...")
    text = fetch_article_playwright(url)
    if text:
        return text, "playwright"

    return "", "unavailable"
```

**Step 4: Update preview in `__main__` to use `fetch_article`**

```python
        text, method = fetch_article(a["url"])
        if text:
            print(f"    [{method}] {len(text)} chars — {text[:120]}...")
        else:
            print(f"    [PAYWALL/UNAVAILABLE]")
```

**Step 5: Run and check playwright kicks in as fallback**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python scrape_news.py AAPL
```

**Step 6: Commit**

```bash
git add scrape_news.py
git commit -m "feat: add playwright fallback for paywalled articles"
```

---

### Task 5: TXT writer and main loop

**Files:**
- Modify: `browser_research/scrape_news.py`

**Step 1: Add `write_ticker_txt(ticker, articles_with_content)` function**

```python
def write_ticker_txt(ticker: str, articles: list[dict]) -> Path:
    """
    articles: list of {title, url, datetime_str, text, method}
    Writes to output/TICKER_YYYYMMDD_HHMMSS.txt to avoid collisions.
    Returns path written.
    """
    now = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = OUTPUT_DIR / f"{ticker}_{now}.txt"

    lines = [
        "=" * 60,
        f"TICKER: {ticker}  |  {datetime.date.today()}",
        "=" * 60,
        "",
    ]

    for i, a in enumerate(articles, 1):
        lines.append(f"[{i}] {a['title']}")
        lines.append(f"Date: {a['datetime_str']}")
        lines.append(f"URL: {a['url']}")
        lines.append(f"Source: {a['method']}")
        lines.append("")
        if a["text"]:
            lines.append(a["text"])
        else:
            lines.append("[PAYWALL / UNAVAILABLE — content could not be retrieved]")
        lines.append("")
        lines.append("-" * 60)
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path
```

**Step 2: Replace `__main__` preview loop with full run**

```python
if __name__ == "__main__":
    tickers = load_tickers(sys.argv[1:])
    print(f"Tickers: {', '.join(tickers)}")

    for ticker in tickers:
        print(f"\n{'='*50}\n  {ticker}\n{'='*50}")
        articles = fetch_finviz_news(ticker)
        if not articles:
            print("  No news found, skipping.")
            continue

        print(f"  Found {len(articles)} articles, fetching content...")
        enriched = []
        for i, a in enumerate(articles, 1):
            print(f"  [{i}/{len(articles)}] {a['title'][:60]}...")
            text, method = fetch_article(a["url"])
            enriched.append({**a, "text": text, "method": method})
            print(f"    → {method} ({len(text)} chars)")

        out_path = write_ticker_txt(ticker, enriched)
        print(f"\n  Saved: {out_path}")
```

**Step 3: Run full scrape on one ticker**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python scrape_news.py AAPL
```

Expected: progress printed, TXT file created in `output/`.

**Step 4: Open and inspect the TXT file**

```bash
cat /Users/ph/browser_research/output/AAPL_*.txt | head -80
```

Verify: articles with title, date, URL, and content (or paywall notice).

**Step 5: Commit**

```bash
git add scrape_news.py
git commit -m "feat: write per-ticker news TXT with full article content"
```

---

### Task 6: Final check — run on full portfolio

**Step 1: Run on all tickers**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python scrape_news.py
```

**Step 2: List output files**

```bash
ls -lh /Users/ph/browser_research/output/
```

**Step 3: Spot-check one file**

```bash
head -100 /Users/ph/browser_research/output/$(ls /Users/ph/browser_research/output/ | head -1)
```

**Step 4: Note any issues** — paywall rate, missing tickers, errors — for next iteration.

**Step 5: Commit**

```bash
git add -A
git commit -m "feat: complete news scraper MVP — requests + playwright fallback"
```
