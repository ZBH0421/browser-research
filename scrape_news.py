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

import os
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
load_dotenv()

# 需要走 proxy 的 domain（Oracle VM IP 被封鎖）
PROXY_DOMAINS = {
    "businesswire.com",
    "prnewswire.com",
}

def _get_proxies(url: str) -> dict | None:
    """若 URL 的 domain 在封鎖名單內，回傳 proxy 設定；否則回傳 None。"""
    from urllib.parse import urlparse
    domain = urlparse(url).netloc.lower().lstrip("www.")
    if any(domain.endswith(d) for d in PROXY_DOMAINS):
        proxy_url = os.getenv("SCRAPER_PROXY_URL")
        if proxy_url:
            return {"http": proxy_url, "https": proxy_url}
        print(f"    [proxy] {domain} 需要 proxy，但 SCRAPER_PROXY_URL 未設定")
    return None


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

        url = link["href"]
        if url.startswith("/"):
            url = "https://finviz.com" + url
        articles.append({
            "title": link.text.strip(),
            "url": url,
            "datetime_str": datetime_str,
        })

    return articles


def fetch_article_requests(url: str) -> str | None:
    """
    Fetch article text via requests. Returns None if paywall/insufficient content.
    特定 domain 自動走 proxy + curl-cffi Chrome 指紋（見 PROXY_DOMAINS）。
    """
    try:
        proxies = _get_proxies(url)
        if proxies:
            # 需要 proxy 的 domain 同時用 curl-cffi 模擬 Chrome TLS 指紋
            try:
                from curl_cffi import requests as cffi_requests
                resp = cffi_requests.get(url, impersonate="chrome120",
                                         proxies=proxies, timeout=15)
                resp.raise_for_status()
            except ImportError:
                resp = requests.get(url, headers=HEADERS, proxies=proxies, timeout=15)
                resp.raise_for_status()
        else:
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


def fetch_article_playwright(url: str) -> str | None:
    """
    Fetch article text via headless Chromium. Returns None if still insufficient.
    """
    try:
        from playwright.sync_api import sync_playwright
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


def load_tickers(args: list[str]) -> list[str]:
    if args:
        return [t.upper() for t in args]
    with open(PORTFOLIO_PATH) as f:
        portfolio = json.load(f)
    return [item["ticker"] for item in portfolio]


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
