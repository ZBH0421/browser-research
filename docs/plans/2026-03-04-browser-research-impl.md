# Browser Research Agent Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a browser-use agent that visits finviz.com for each stock ticker in portfolio.json, reads news links, summarizes with local LLM (LM Studio), and prints to terminal.

**Architecture:** Standalone Python script in `/Users/ph/browser_research/`. Uses `browser-use` for browser automation, `langchain-openai` pointing to LM Studio's OpenAI-compatible API. Reads tickers from `../stock_watchlist/portfolio.json`.

**Tech Stack:** Python 3.14, browser-use, langchain-openai, python-dotenv, Playwright (auto-installed by browser-use)

---

### Task 1: Create venv and install dependencies

**Files:**
- Create: `/Users/ph/browser_research/requirements.txt`
- Create: `/Users/ph/browser_research/.env`
- Create: `/Users/ph/browser_research/.gitignore`

**Step 1: Create venv**

```bash
cd /Users/ph/browser_research
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3 -m venv venv
```

Expected: `venv/` directory created.

**Step 2: Create requirements.txt**

```
browser-use
langchain-openai
python-dotenv
```

**Step 3: Install dependencies**

```bash
cd /Users/ph/browser_research
venv/bin/pip install -r requirements.txt
```

Expected: All packages install successfully. This will take a minute.

**Step 4: Install Playwright browser (Chromium)**

```bash
cd /Users/ph/browser_research
venv/bin/playwright install chromium
```

Expected: Chromium downloaded and installed.

**Step 5: Create .env**

```
LM_STUDIO_BASE_URL=http://localhost:1234/v1
LM_STUDIO_MODEL=qwen3.5-27b
```

> NOTE: After LM Studio server is started, verify the exact model identifier in the LM Studio UI under "Local Server" tab, then update `LM_STUDIO_MODEL` accordingly.

**Step 6: Create .gitignore**

```
venv/
.env
__pycache__/
*.pyc
results/
```

**Step 7: Commit**

```bash
cd /Users/ph/browser_research
git init
git add requirements.txt .gitignore docs/
git commit -m "feat: init browser_research project"
```

---

### Task 2: Verify LM Studio connectivity

**Files:**
- Create: `/Users/ph/browser_research/check_llm.py` (temporary test script)

**Step 1: Make sure LM Studio is running**

Open LM Studio → Local Server tab → Load a model → Start Server.
Verify it shows: `Server running on http://localhost:1234`

**Step 2: Write connectivity check script**

```python
# check_llm.py
import os
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage

load_dotenv()

llm = ChatOpenAI(
    base_url=os.getenv("LM_STUDIO_BASE_URL"),
    api_key="lm-studio",
    model=os.getenv("LM_STUDIO_MODEL"),
)

response = llm.invoke([HumanMessage(content="Reply with: LM Studio connected OK")])
print(response.content)
```

**Step 3: Run it**

```bash
cd /Users/ph/browser_research
venv/bin/python check_llm.py
```

Expected output: Some response text from the model confirming connection.

If error `Connection refused`: LM Studio server is not started — go to LM Studio and start the local server.

If error `model not found`: Check the exact model name in LM Studio Local Server tab and update `.env`.

**Step 4: Delete check script after success**

```bash
rm check_llm.py
```

---

### Task 3: Write agent.py

**Files:**
- Create: `/Users/ph/browser_research/agent.py`

**Step 1: Write agent.py**

```python
import os
import sys
import json
import asyncio
from pathlib import Path
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from browser_use import Agent

load_dotenv()

PORTFOLIO_PATH = Path(__file__).parent.parent / "stock_watchlist" / "portfolio.json"

def load_tickers(args: list[str]) -> list[str]:
    if args:
        return [t.upper() for t in args]
    with open(PORTFOLIO_PATH) as f:
        portfolio = json.load(f)
    return [item["ticker"] for item in portfolio]

def make_llm() -> ChatOpenAI:
    return ChatOpenAI(
        base_url=os.getenv("LM_STUDIO_BASE_URL", "http://localhost:1234/v1"),
        api_key="lm-studio",
        model=os.getenv("LM_STUDIO_MODEL", "qwen3.5-27b"),
        temperature=0.3,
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

async def research_ticker(ticker: str, llm: ChatOpenAI) -> None:
    print(f"\n{'='*60}")
    print(f"  Researching: {ticker}")
    print(f"{'='*60}")
    agent = Agent(task=make_task(ticker), llm=llm)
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
```

**Step 2: Commit**

```bash
cd /Users/ph/browser_research
git add agent.py
git commit -m "feat: add browser research agent"
```

---

### Task 4: Smoke test with single ticker

**Step 1: Make sure LM Studio server is running with model loaded**

**Step 2: Run with one ticker**

```bash
cd /Users/ph/browser_research
venv/bin/python agent.py AAPL
```

Expected: Browser opens, navigates to finviz.com/quote.ashx?t=AAPL, clicks news links, prints a summary.

**Common issues:**

| Error | Fix |
|-------|-----|
| `Connection refused` | Start LM Studio local server |
| `model not found` | Update `LM_STUDIO_MODEL` in `.env` to match LM Studio's model identifier |
| `playwright browser not found` | Run `venv/bin/playwright install chromium` again |
| Browser opens but agent hangs | The model may be too slow — try with a shorter task or smaller model |

**Step 3: If working, run full watchlist**

```bash
venv/bin/python agent.py
```

---
