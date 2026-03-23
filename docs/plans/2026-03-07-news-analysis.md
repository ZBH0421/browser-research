# News Analysis (Tagging + Summarization) Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build `analyze_news.py` that reads scraped news TXT, tags each article bullish/bearish/neutral via LLM, then produces a ticker-level summary.

**Architecture:** Parse existing `scrape_news.py` TXT output → call LLM per article for sentiment tag → aggregate results → call LLM once for overall summary → write analysis TXT. Supports both Groq API and LM Studio via `--provider` flag.

**Tech Stack:** `groq` Python SDK, `openai` SDK (for LM Studio), `python-dotenv`, standard library only otherwise.

---

### Task 1: Install groq SDK and scaffold script

**Files:**
- Modify: `/Users/ph/browser_research/requirements.txt`
- Create: `/Users/ph/browser_research/analyze_news.py`

**Step 1: Install groq SDK**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && pip install groq
```

Expected: `Successfully installed groq-x.x.x`

**Step 2: Verify .env has Groq key**

```bash
grep GROQ /Users/ph/browser_research/.env
```

Expected:
```
GROQ_API_KEY=gsk_...
GROQ_MODEL=llama-3.3-70b-versatile
```

**Step 3: Create skeleton**

```python
"""
analyze_news.py — Tag and summarize scraped news articles using LLM.

Usage:
    python analyze_news.py ONDS                      # latest TXT, groq
    python analyze_news.py ONDS --limit 5            # test 5 articles
    python analyze_news.py ONDS --provider lmstudio
    python analyze_news.py AAPL NVDA                 # multiple tickers
"""
import sys
import json
import argparse
import datetime
import re
from pathlib import Path
from dotenv import load_dotenv
import os

load_dotenv()

OUTPUT_DIR = Path(__file__).parent / "output"


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("tickers", nargs="+")
    parser.add_argument("--limit", type=int, default=None,
                        help="Max articles to analyze (for testing)")
    parser.add_argument("--provider", choices=["groq", "lmstudio"],
                        default="groq")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    print(f"Provider: {args.provider}")
    print(f"Tickers: {', '.join(args.tickers)}")
    print(f"Limit: {args.limit or 'all'}")
```

**Step 4: Run to verify no import errors**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python analyze_news.py ONDS --limit 5
```

Expected:
```
Provider: groq
Tickers: ONDS
Limit: 5
```

**Step 5: Commit**

```bash
cd /Users/ph/browser_research && git add analyze_news.py requirements.txt
git commit -m "feat: scaffold analyze_news.py with CLI args"
```

---

### Task 2: TXT parser

**Files:**
- Modify: `/Users/ph/browser_research/analyze_news.py`

**Step 1: Add `find_latest_txt(ticker)` and `parse_articles(path)` functions**

Add after the imports:

```python
def find_latest_txt(ticker: str) -> Path | None:
    """Find the most recent scrape_news TXT for this ticker (not analysis files)."""
    candidates = sorted(
        [f for f in OUTPUT_DIR.glob(f"{ticker}_*.txt")
         if "_analysis" not in f.name],
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def parse_articles(path: Path) -> list[dict]:
    """
    Parse scrape_news TXT into list of {title, date, url, content}.
    Each article block is separated by a line of dashes.
    """
    text = path.read_text(encoding="utf-8")
    blocks = re.split(r"-{60}", text)
    articles = []
    for block in blocks:
        lines = block.strip().splitlines()
        if not lines:
            continue
        # First line: [N] Title
        title_match = re.match(r"\[\d+\]\s+(.+)", lines[0])
        if not title_match:
            continue
        title = title_match.group(1).strip()

        date, url, content_lines = "", "", []
        in_content = False
        for line in lines[1:]:
            if line.startswith("Date:"):
                date = line[5:].strip()
            elif line.startswith("URL:"):
                url = line[4:].strip()
            elif line.startswith("Source:"):
                in_content = True  # content starts after Source line
            elif in_content:
                content_lines.append(line)

        content = "\n".join(content_lines).strip()
        if content and content != "[PAYWALL / UNAVAILABLE — content could not be retrieved]":
            articles.append({"title": title, "date": date,
                              "url": url, "content": content})
    return articles
```

**Step 2: Wire into `__main__` for a quick parse test**

Replace the `__main__` block:

```python
if __name__ == "__main__":
    args = parse_args()
    for ticker in args.tickers:
        txt_path = find_latest_txt(ticker)
        if not txt_path:
            print(f"No TXT found for {ticker}")
            continue
        articles = parse_articles(txt_path)
        limit = args.limit or len(articles)
        articles = articles[:limit]
        print(f"\n{ticker}: {len(articles)} articles parsed from {txt_path.name}")
        for a in articles[:3]:
            print(f"  [{a['date']}] {a['title'][:60]}")
            print(f"    content: {len(a['content'])} chars")
```

**Step 3: Run to verify parsing works**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python analyze_news.py ONDS --limit 5
```

Expected: 5 articles with titles, dates, and content char counts printed.

**Step 4: Commit**

```bash
git add analyze_news.py
git commit -m "feat: parse scrape_news TXT into article dicts"
```

---

### Task 3: LLM client (Groq + LM Studio)

**Files:**
- Modify: `/Users/ph/browser_research/analyze_news.py`

**Step 1: Add `make_llm_client(provider)` and `call_llm(client, provider, prompt)` functions**

```python
def make_llm_client(provider: str):
    if provider == "groq":
        from groq import Groq
        return Groq(api_key=os.getenv("GROQ_API_KEY"))
    else:  # lmstudio
        from openai import OpenAI
        return OpenAI(
            base_url=os.getenv("LM_STUDIO_BASE_URL", "http://localhost:1234/v1"),
            api_key="lm-studio",
        )


def call_llm(client, provider: str, prompt: str) -> str:
    model = (os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
             if provider == "groq"
             else os.getenv("LM_STUDIO_MODEL", "qwen3.5-35b-a3b"))

    if provider == "groq":
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=200,
        )
    else:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=200,
            extra_body={"enable_thinking": False},
        )
    return resp.choices[0].message.content.strip()
```

**Step 2: Quick connectivity test in `__main__`**

Add after articles parsing:

```python
        client = make_llm_client(args.provider)
        test_resp = call_llm(client, args.provider, "Reply with just: OK")
        print(f"LLM ({args.provider}) test: {test_resp}")
```

**Step 3: Run connectivity test**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python analyze_news.py ONDS --limit 1 --provider groq
```

Expected: `LLM (groq) test: OK`

**Step 4: Commit**

```bash
git add analyze_news.py
git commit -m "feat: add LLM client for groq and lmstudio"
```

---

### Task 4: Per-article sentiment tagging

**Files:**
- Modify: `/Users/ph/browser_research/analyze_news.py`

**Step 1: Add `tag_article(client, provider, ticker, article)` function**

```python
def tag_article(client, provider: str, ticker: str, article: dict) -> dict:
    """Returns article dict with added 'sentiment' and 'reason' keys."""
    prompt = (
        f"Article about {ticker}:\n"
        f"Title: {article['title']}\n"
        f"{article['content'][:800]}\n\n"
        f"Is this news bullish, bearish, or neutral for {ticker}?\n"
        f'Reply ONLY in JSON: {{"sentiment": "bullish|bearish|neutral", "reason": "one sentence max"}}'
    )
    raw = call_llm(client, provider, prompt)

    # Extract JSON even if LLM adds extra text
    match = re.search(r'\{.*?\}', raw, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group())
            sentiment = data.get("sentiment", "neutral").lower()
            if sentiment not in ("bullish", "bearish", "neutral"):
                sentiment = "neutral"
            return {**article, "sentiment": sentiment,
                    "reason": data.get("reason", "")}
        except json.JSONDecodeError:
            pass

    # Fallback: keyword scan
    lower = raw.lower()
    sentiment = "bullish" if "bullish" in lower else "bearish" if "bearish" in lower else "neutral"
    return {**article, "sentiment": sentiment, "reason": raw[:100]}
```

**Step 2: Wire tagging into `__main__`**

Replace the LLM test call with:

```python
        import time
        tagged = []
        for i, a in enumerate(articles, 1):
            t0 = time.time()
            result = tag_article(client, args.provider, ticker, a)
            elapsed = time.time() - t0
            tagged.append(result)
            print(f"  [{i}/{len(articles)}] {result['sentiment'].upper():8} "
                  f"({elapsed:.1f}s) {a['title'][:50]}")
            print(f"           {result['reason'][:80]}")
```

**Step 3: Run tagging test**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python analyze_news.py ONDS --limit 5 --provider groq
```

Expected: 5 articles each tagged bullish/bearish/neutral with timing per article. Groq should be under 2 seconds each.

**Step 4: Also test lmstudio**

```bash
python analyze_news.py ONDS --limit 5 --provider lmstudio
```

Note timing difference.

**Step 5: Commit**

```bash
git add analyze_news.py
git commit -m "feat: tag each article bullish/bearish/neutral via LLM"
```

---

### Task 5: Ticker-level summary + output writer

**Files:**
- Modify: `/Users/ph/browser_research/analyze_news.py`

**Step 1: Add `summarize_ticker(client, provider, ticker, tagged)` function**

```python
def summarize_ticker(client, provider: str, ticker: str,
                     tagged: list[dict]) -> str:
    bullish = [a for a in tagged if a["sentiment"] == "bullish"]
    bearish = [a for a in tagged if a["sentiment"] == "bearish"]
    neutral = [a for a in tagged if a["sentiment"] == "neutral"]

    bull_reasons = "\n".join(f"- {a['reason']}" for a in bullish[:5])
    bear_reasons = "\n".join(f"- {a['reason']}" for a in bearish[:5])

    prompt = (
        f"News analysis for {ticker} — {len(tagged)} articles:\n"
        f"{len(bullish)} bullish, {len(bearish)} bearish, {len(neutral)} neutral\n\n"
        f"Key bullish signals:\n{bull_reasons or '(none)'}\n\n"
        f"Key bearish signals:\n{bear_reasons or '(none)'}\n\n"
        f"Write a 3-sentence overall market sentiment summary for {ticker}."
    )
    return call_llm(client, provider, prompt)
```

**Step 2: Add `write_analysis(ticker, provider, tagged, summary)` function**

```python
def write_analysis(ticker: str, provider: str,
                   tagged: list[dict], summary: str) -> Path:
    now = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = OUTPUT_DIR / f"{ticker}_{now}_analysis.txt"

    bullish = sum(1 for a in tagged if a["sentiment"] == "bullish")
    bearish = sum(1 for a in tagged if a["sentiment"] == "bearish")
    neutral = sum(1 for a in tagged if a["sentiment"] == "neutral")

    lines = [
        "=" * 60,
        f"TICKER: {ticker}  |  {datetime.date.today()}  |  provider: {provider}",
        "=" * 60,
        "",
        "OVERALL SUMMARY",
        "-" * 40,
        summary,
        "",
        f"Sentiment: {bullish} bullish / {bearish} bearish / {neutral} neutral",
        "",
        "=" * 60,
        "ARTICLE DETAILS",
        "=" * 60,
        "",
    ]
    for i, a in enumerate(tagged, 1):
        tag = a["sentiment"].upper()
        lines += [
            f"[{i}] {tag}  — {a['title']}",
            f"Reason: {a['reason']}",
            f"Date:   {a['date']}",
            f"URL:    {a['url']}",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
```

**Step 3: Replace `__main__` with full pipeline**

```python
if __name__ == "__main__":
    import time
    args = parse_args()
    client = make_llm_client(args.provider)

    for ticker in args.tickers:
        txt_path = find_latest_txt(ticker)
        if not txt_path:
            print(f"No TXT found for {ticker}")
            continue

        articles = parse_articles(txt_path)
        limit = args.limit or len(articles)
        articles = articles[:limit]
        print(f"\n{'='*50}\n  {ticker} — {len(articles)} articles ({args.provider})\n{'='*50}")

        tagged = []
        for i, a in enumerate(articles, 1):
            t0 = time.time()
            result = tag_article(client, args.provider, ticker, a)
            elapsed = time.time() - t0
            tagged.append(result)
            print(f"  [{i:3}/{len(articles)}] {result['sentiment'].upper():8} "
                  f"({elapsed:.1f}s) {a['title'][:50]}")

        print(f"\n  Generating summary...")
        summary = summarize_ticker(client, args.provider, ticker, tagged)
        print(f"\n  {summary[:200]}...")

        out = write_analysis(ticker, args.provider, tagged, summary)
        print(f"\n  Saved: {out}")
```

**Step 4: Run full pipeline on 5 articles**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && python analyze_news.py ONDS --limit 5 --provider groq
```

Expected: 5 articles tagged, summary printed, analysis TXT saved.

**Step 5: Check output file**

```bash
cat /Users/ph/browser_research/output/ONDS_*_analysis.txt
```

**Step 6: Commit**

```bash
git add analyze_news.py
git commit -m "feat: complete analyze_news.py with tagging, summary, and TXT output"
```

---

### Task 6: Speed comparison — Groq vs LM Studio

**Step 1: Run 10 articles on Groq**

```bash
cd /Users/ph/browser_research && source venv/bin/activate && time python analyze_news.py ONDS --limit 10 --provider groq
```

Note total time.

**Step 2: Run same 10 articles on LM Studio**

```bash
time python analyze_news.py ONDS --limit 10 --provider lmstudio
```

Note total time.

**Step 3: Compare quality of output**

```bash
ls -lh /Users/ph/browser_research/output/ONDS_*_analysis.txt
```

Open both files and compare sentiment accuracy and summary quality.
