"""
fetch_yf_news.py — Yahoo Finance news via yfinance (no API key required).
Returns up to 10 recent articles per ticker.
"""
import datetime


def fetch_yf_news(ticker: str) -> list[dict]:
    """
    Fetch recent news for a ticker via yfinance.
    Returns list of standardized article dicts.
    """
    try:
        import yfinance as yf
        items = yf.Ticker(ticker).news or []
    except Exception as e:
        raise RuntimeError(f"yfinance fetch failed: {e}")

    articles = []
    for item in items:
        content = item.get("content", {})
        title = content.get("title", "")
        url = (content.get("canonicalUrl") or content.get("clickThroughUrl") or {}).get("url", "")
        if not title or not url:
            continue

        pub = content.get("pubDate", "")
        try:
            dt = datetime.datetime.strptime(pub, "%Y-%m-%dT%H:%M:%SZ")
            datetime_str = dt.strftime("%b-%d-%y %I:%M%p")
        except Exception:
            datetime_str = pub

        articles.append({
            "title": title,
            "url": url,
            "datetime_str": datetime_str,
            "content": content.get("summary", ""),
            "source": "yahoo",
        })

    return articles
