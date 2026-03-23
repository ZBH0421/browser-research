"""
collect_news.py — Use browser_use agent to collect raw Finviz news (no summarization).
Output saved to output/TICKER_YYYYMMDD_HHMMSS_agent.txt

Usage:
    python collect_news.py AAPL
    python collect_news.py AAPL TSLA
    python collect_news.py          # all tickers from portfolio
"""
import os
import sys
import json
import asyncio
import datetime
from pathlib import Path
from dotenv import load_dotenv
import httpx
from browser_use.llm.openai.chat import ChatOpenAI
from browser_use import Agent

load_dotenv()

PORTFOLIO_PATH = Path(__file__).parent.parent / "stock_watchlist" / "portfolio.json"
OUTPUT_DIR = Path(__file__).parent / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

LLM_TIMEOUT = 600
STEP_TIMEOUT = 600


def load_tickers(args: list[str]) -> list[str]:
    if args:
        return [t.upper() for t in args]
    with open(PORTFOLIO_PATH) as f:
        portfolio = json.load(f)
    return [item["ticker"] for item in portfolio]


class ChatOpenAINoThink(ChatOpenAI):
    def get_client(self):
        client = super().get_client()
        orig_create = client.chat.completions.create

        async def _no_think(*args, **kwargs):
            kwargs.setdefault("extra_body", {})["enable_thinking"] = False
            return await orig_create(*args, **kwargs)

        client.chat.completions.create = _no_think
        return client


def make_llm() -> ChatOpenAINoThink:
    return ChatOpenAINoThink(
        base_url=os.getenv("LM_STUDIO_BASE_URL", "http://localhost:1234/v1"),
        api_key="lm-studio",
        model=os.getenv("LM_STUDIO_MODEL", "qwen3.5-27b"),
        temperature=0.3,
        timeout=httpx.Timeout(LLM_TIMEOUT, connect=10.0),
    )


def make_task(ticker: str) -> str:
    return (
        f"Go to https://finviz.com/quote.ashx?t={ticker} . "
        f"Find the news table on the page. "
        f"For each news article listed, collect: "
        f"(1) the headline/title, "
        f"(2) the published date and time, "
        f"(3) click into the article link and copy the full article text. "
        f"Do NOT summarize. Return the raw collected data for each article in this exact format:\n"
        f"---\n"
        f"TITLE: <headline>\n"
        f"DATE: <published date and time>\n"
        f"URL: <article url>\n"
        f"CONTENT:\n<full article text>\n"
        f"---\n"
        f"Repeat for every article. If an article is behind a paywall or cannot be read, write CONTENT: [PAYWALL]."
    )


async def collect_ticker(ticker: str, llm: ChatOpenAINoThink) -> None:
    print(f"\n{'='*60}")
    print(f"  Collecting: {ticker}")
    print(f"{'='*60}")

    agent = Agent(
        task=make_task(ticker),
        llm=llm,
        llm_timeout=LLM_TIMEOUT,
        step_timeout=STEP_TIMEOUT,
        use_vision=False,
        max_clickable_elements_length=8000,
        max_history_items=6,
    )
    result = await agent.run()

    # Save to TXT
    now = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = OUTPUT_DIR / f"{ticker}_{now}_agent.txt"

    header = (
        f"{'='*60}\n"
        f"TICKER: {ticker}  |  {datetime.date.today()}  |  via browser_use agent\n"
        f"{'='*60}\n\n"
    )
    out_path.write_text(header + str(result), encoding="utf-8")
    print(f"\n  Saved: {out_path}")


async def main() -> None:
    tickers = load_tickers(sys.argv[1:])
    llm = make_llm()
    print(f"Collect targets: {', '.join(tickers)}")
    print(f"LLM: {os.getenv('LM_STUDIO_MODEL')} @ {os.getenv('LM_STUDIO_BASE_URL')}")
    for ticker in tickers:
        await collect_ticker(ticker, llm)


if __name__ == "__main__":
    asyncio.run(main())
