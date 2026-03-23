"""
fetch_av_news.py — Alpha Vantage News Sentiment API

Single API call fetches news for ALL monitored tickers at once.
Free tier: 25 requests/day → run once per hour = 24 calls/day.

AV articles already include English summaries and sentiment scores.
We use FinBERT for our own sentiment, and Groq to translate the
English summary into Traditional Chinese.
"""
import os
import requests
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

AV_BASE = "https://www.alphavantage.co/query"
AV_API_KEY = os.getenv("AV_API_KEY", "")
AV_LIMIT = 50  # max articles per request (AV max is 1000 on premium, 50 free)


def fetch_av_news(tickers: list[str]) -> list[dict]:
    """
    Single API call to AV News Sentiment for all tickers at once.
    Returns raw feed list from AV response.
    Raises RuntimeError if daily limit is hit.
    """
    if not AV_API_KEY:
        raise RuntimeError("AV_API_KEY not set in .env")

    params = {
        "function": "NEWS_SENTIMENT",
        "tickers": ",".join(tickers),
        "limit": AV_LIMIT,
        "sort": "LATEST",
        "apikey": AV_API_KEY,
    }
    resp = requests.get(AV_BASE, params=params, timeout=30)
    data = resp.json()

    if "Information" in data:
        raise RuntimeError(f"AV 超過限制：{data['Information']}")
    if "Note" in data:
        raise RuntimeError(f"AV rate limit：{data['Note']}")

    return data.get("feed", [])


def parse_av_datetime(s: str) -> str:
    """Convert '20260316T103000' → 'Mar-16-26 10:30AM'"""
    try:
        dt = datetime.strptime(s, "%Y%m%dT%H%M%S")
        return dt.strftime("%b-%d-%y %I:%M%p")
    except Exception:
        return s


def group_by_ticker(feed: list[dict], tracked: set[str]) -> dict[str, list[dict]]:
    """
    Group AV feed articles by ticker.
    Each article appears once per relevant ticker with that ticker's sentiment.
    Only includes tickers in `tracked`. Filters low-relevance articles (< 0.3).
    """
    result: dict[str, list[dict]] = {t: [] for t in tracked}

    for item in feed:
        title = item.get("title", "")
        url = item.get("url", "")
        summary = item.get("summary", "")          # AV-provided English summary
        pub_time = parse_av_datetime(item.get("time_published", ""))

        for ts in item.get("ticker_sentiment", []):
            ticker = ts.get("ticker", "").upper()
            if ticker not in result:
                continue
            relevance = float(ts.get("relevance_score", 0))
            if relevance < 0.3:              # skip low-relevance mentions
                continue
            result[ticker].append({
                "title": title,
                "url": url,
                "datetime_str": pub_time,
                "content": summary,          # AV summary used as content
                "av_sentiment": ts.get("ticker_sentiment_label", "Neutral"),
                "av_score": float(ts.get("ticker_sentiment_score", 0)),
                "source": "alphavantage",
            })

    return result


def fetch_and_group(tickers: list[str], batch_size: int = 5) -> dict[str, list[dict]]:
    """Fetch in batches of batch_size tickers to avoid AV returning empty feed."""
    import time
    all_feed: list[dict] = []
    for i in range(0, len(tickers), batch_size):
        batch = tickers[i:i + batch_size]
        try:
            all_feed.extend(fetch_av_news(batch))
        except RuntimeError:
            raise
        if i + batch_size < len(tickers):
            time.sleep(15)  # avoid per-minute rate limit between batches
    return group_by_ticker(all_feed, set(tickers))
