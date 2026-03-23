# Browser Research Agent - Design Doc

Date: 2026-03-04

## Overview

A browser automation agent that reads stock tickers from the existing `stock_watchlist/portfolio.json`, visits finviz.com for each ticker, follows news links, reads article content, and uses a local LLM (LM Studio) to summarize findings.

## Architecture

- **Runtime**: Python 3.14, venv
- **Browser automation**: `browser-use` (pip install)
- **LLM**: LM Studio via OpenAI-compatible API (`http://localhost:1234/v1`)
- **Model**: Qwen3.5 27B (configurable via `.env`)

## Workflow

```
portfolio.json → read tickers
For each ticker:
  → browser-use agent opens finviz.com/quote.ashx?t={ticker}
  → finds all news links on page
  → clicks into each link, reads full article content
  → LLM summarizes all news for that ticker
  → print summary to terminal
```

## File Structure

```
browser_research/
├── venv/
├── .env              # LM_STUDIO_BASE_URL, LM_STUDIO_MODEL
├── requirements.txt  # browser-use, langchain-openai, python-dotenv
└── agent.py          # main script
```

## Usage

```bash
python agent.py           # all tickers from portfolio.json
python agent.py AAPL NVDA # specific tickers
```

## LM Studio Config

- Base URL: `http://localhost:1234/v1`
- API key: `lm-studio` (placeholder, not validated)
- Model name: must match identifier shown in LM Studio Local Server tab
