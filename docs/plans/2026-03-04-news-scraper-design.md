# News Scraper Design
Date: 2026-03-04

## Goal
Scrape Finviz news for each ticker in portfolio, save raw content (title, date, full text) to TXT for human review — no LLM involved.

## Script
`browser_research/scrape_news.py`

## Flow
1. Load tickers from `stock_watchlist/portfolio.json` (or CLI args)
2. For each ticker, fetch `https://finviz.com/quote.ashx?t=TICKER` with browser-like headers
3. Parse news table with BeautifulSoup → collect (title, url, datetime) per article
4. For each article URL:
   - Try `requests` with headers first
   - If content too short / paywall detected → try `playwright` headless
   - If still no usable content → skip and mark as "paywall/unavailable"
5. Write to `browser_research/output/TICKER_YYYYMMDD.txt`

## Output Format
```
========================================
TICKER: AAPL  |  2026-03-04
========================================

[1] Article Title Here
Date: Mar 03, 2026 10:30AM
URL: https://...

Full article text...

----------------------------------------
```

## Paywall Handling
- Skip articles with insufficient content (< ~200 chars after stripping)
- Mark skipped articles as `[PAYWALL/UNAVAILABLE]` in TXT

## Dependencies
- `requests`, `beautifulsoup4` (already common)
- `playwright` (fallback, install if not present)
