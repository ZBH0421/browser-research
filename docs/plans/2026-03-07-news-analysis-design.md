# News Analysis (Tagging + Summarization) Design
Date: 2026-03-07

## Goal
Analyze scraped news articles per ticker: tag each article as bullish/bearish/neutral + one-sentence reason, then produce a ticker-level overall summary.

## Script
`browser_research/analyze_news.py`

## Input
TXT files produced by `scrape_news.py` in `output/TICKER_*.txt`

## Flow
1. Parse TXT → list of {title, date, url, content}
2. For each article: send to LLM → {sentiment, reason}
3. Collect all results → send to LLM → 3-sentence ticker summary
4. Write to `output/TICKER_YYYYMMDD_analysis.txt`

## LLM Providers
- `--provider groq` — Groq API (llama-3.3-70b-versatile), fast
- `--provider lmstudio` — local LM Studio (qwen3.5-35b-a3b), free

## Prompts

### Per-article tag
```
Article: {title}
{content[:800]}

Is this news bullish, bearish, or neutral for {ticker}?
Reply ONLY in JSON: {"sentiment": "bullish|bearish|neutral", "reason": "one sentence"}
```

### Ticker summary
```
News analysis for {ticker} — {N} articles:
- {bullish_count} bullish, {bearish_count} bearish, {neutral_count} neutral

Key bullish signals:
{top bullish reasons}

Key bearish signals:
{top bearish reasons}

Write a 3-sentence overall market sentiment summary for {ticker}.
```

## Output Format
```
============================================================
TICKER: ONDS  |  2026-03-07  |  provider: groq
============================================================

OVERALL SUMMARY
...3 sentences...

Sentiment: 45 bullish / 30 bearish / 25 neutral

------------------------------------------------------------
[1] BULLISH  — Article title
Reason: ...
Date: ...

[2] BEARISH  — Article title
...
```

## CLI
```bash
python analyze_news.py ONDS                    # latest TXT, groq
python analyze_news.py ONDS --limit 5          # test with 5 articles
python analyze_news.py ONDS --provider lmstudio
python analyze_news.py AAPL NVDA               # multiple tickers
```
