import os
import sys
import json
import asyncio
from pathlib import Path
from dotenv import load_dotenv
import httpx
from browser_use.llm.openai.chat import ChatOpenAI
from browser_use import Agent

load_dotenv()

PORTFOLIO_PATH = Path(__file__).parent.parent / "stock_watchlist" / "portfolio.json"
LLM_TIMEOUT = 600    # seconds — local LLMs are slow
STEP_TIMEOUT = 600   # seconds — per-step timeout


def load_tickers(args: list[str]) -> list[str]:
    if args:
        return [t.upper() for t in args]
    with open(PORTFOLIO_PATH) as f:
        portfolio = json.load(f)
    return [item["ticker"] for item in portfolio]


class ChatOpenAINoThink(ChatOpenAI):
    """ChatOpenAI that disables Qwen3 thinking mode via extra_body on every request."""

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
        f"Find all news article links on the page. "
        f"Click into each news link and read the full article content. "
        f"After reading all articles, summarize the key news and insights for {ticker} "
        f"in a concise report: main events, analyst opinions, price catalysts. "
        f"Return only the final summary report."
    )


async def research_ticker(ticker: str, llm: ChatOpenAINoThink) -> None:
    print(f"\n{'='*60}")
    print(f"  Researching: {ticker}")
    print(f"{'='*60}")
    agent = Agent(
        task=make_task(ticker),
        llm=llm,
        llm_timeout=LLM_TIMEOUT,
        step_timeout=STEP_TIMEOUT,
        use_vision=False,              # no screenshots — saves ~80% prompt size
        max_clickable_elements_length=8000,  # trim DOM to fit local LLM context
        max_history_items=6,           # limit accumulated history tokens (min 6)
    )
    result = await agent.run()
    print(result)


async def main() -> None:
    tickers = load_tickers(sys.argv[1:])
    llm = make_llm()
    print(f"Research targets: {', '.join(tickers)}")
    print(f"LLM: {os.getenv('LM_STUDIO_MODEL')} @ {os.getenv('LM_STUDIO_BASE_URL')}")
    for ticker in tickers:
        await research_ticker(ticker, llm)


if __name__ == "__main__":
    asyncio.run(main())
