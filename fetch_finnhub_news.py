"""
fetch_finnhub_news.py — Finnhub Company News API
Free tier: 60 calls/minute, no daily limit.
Endpoint: GET /api/v1/company-news?symbol=AAPL&from=YYYY-MM-DD&to=YYYY-MM-DD
"""
import os
import requests
import datetime
from dotenv import load_dotenv

load_dotenv()

FINNHUB_BASE = "https://finnhub.io/api/v1"
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")


def fetch_finnhub_news(ticker: str, days_back: int = 2) -> list[dict]:
    """
    Fetch recent company news for a single ticker.
    Returns list of standardized article dicts.
    Raises RuntimeError on API errors.
    """
    if not FINNHUB_API_KEY:
        raise RuntimeError("FINNHUB_API_KEY not set in .env")

    today = datetime.date.today()
    from_date = (today - datetime.timedelta(days=days_back)).isoformat()
    to_date = today.isoformat()

    resp = requests.get(
        f"{FINNHUB_BASE}/company-news",
        params={
            "symbol": ticker,
            "from": from_date,
            "to": to_date,
            "token": FINNHUB_API_KEY,
        },
        timeout=15,
    )

    if resp.status_code == 429:
        raise RuntimeError("Finnhub rate limit hit")
    if resp.status_code != 200:
        raise RuntimeError(f"Finnhub HTTP {resp.status_code}")

    data = resp.json()
    if not isinstance(data, list):
        raise RuntimeError(f"Finnhub 異常回應：{data}")

    articles = []
    for item in data:
        url = item.get("url", "")
        title = item.get("headline", "")
        if not url or not title:
            continue

        ts = item.get("datetime", 0)
        try:
            dt = datetime.datetime.fromtimestamp(ts)
            datetime_str = dt.strftime("%b-%d-%y %I:%M%p")
        except Exception:
            datetime_str = ""

        articles.append({
            "title": title,
            "url": url,
            "datetime_str": datetime_str,
            "content": item.get("summary", ""),
            "source": "finnhub",
        })

    return articles
