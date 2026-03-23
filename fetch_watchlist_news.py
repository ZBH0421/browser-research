"""
fetch_watchlist_news.py — Fetch Finviz news for watchlist tickers using crawl4ai + trafilatura.
"""
import asyncio
import datetime
import json
from pathlib import Path

import requests
import trafilatura
from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig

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
}


def load_tickers() -> list[str]:
    with open(PORTFOLIO_PATH) as f:
        return [item["ticker"] for item in json.load(f)]


def get_finviz_news(ticker: str) -> list[dict]:
    """Fetch news list from Finviz page via requests."""
    url = f"https://finviz.com/quote.ashx?t={ticker}"
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    table = soup.find("table", id="news-table")
    if not table:
        print(f"  [!] No news table for {ticker}")
        return []

    articles = []
    last_date = ""
    for row in table.find_all("tr"):
        cells = row.find_all("td")
        if len(cells) < 2:
            continue
        date_cell = cells[0].text.strip()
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


async def fetch_content(url: str, crawler: AsyncWebCrawler) -> tuple[str, str]:
    """Returns (text, status). Uses crawl4ai + trafilatura."""
    config = CrawlerRunConfig(
        word_count_threshold=20,
        remove_overlay_elements=True,
        wait_until="domcontentloaded",
    )
    try:
        result = await crawler.arun(url=url, config=config)
        if not result.success or not result.html:
            return "", "FAIL (fetch)"
        text = trafilatura.extract(result.html, include_comments=False, include_tables=False)
        if text and len(text) > 200:
            return text, f"OK ({len(text)} chars)"
        return "", "FAIL (paywall/insufficient)"
    except Exception as e:
        return "", f"ERROR: {str(e)[:60]}"


async def process_ticker(ticker: str) -> None:
    print(f"\n{'='*50}\n  {ticker}\n{'='*50}")

    articles = get_finviz_news(ticker)
    if not articles:
        print("  No news found.")
        return
    print(f"  Found {len(articles)} articles on Finviz")

    now = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = OUTPUT_DIR / f"{ticker}_{now}_news.txt"

    lines = [
        "=" * 60,
        f"TICKER: {ticker}  |  {datetime.date.today()}",
        "=" * 60,
        "",
    ]

    async with AsyncWebCrawler(config=BrowserConfig(headless=True)) as crawler:
        for i, a in enumerate(articles, 1):
            print(f"  [{i}/{len(articles)}] {a['title'][:60]}")
            text, status = await fetch_content(a["url"], crawler)
            print(f"    → {status}")

            lines += [
                f"[{i}] {a['title']}",
                f"Date: {a['datetime_str']}",
                f"URL:  {a['url']}",
                f"Status: {status}",
                "",
                text if text else "[PAYWALL / UNAVAILABLE]",
                "",
                "-" * 60,
                "",
            ]

    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n  Saved: {out_path}")


async def main():
    tickers = load_tickers()
    print(f"Watchlist: {', '.join(tickers)}")
    for ticker in tickers:
        await process_ticker(ticker)


if __name__ == "__main__":
    asyncio.run(main())
