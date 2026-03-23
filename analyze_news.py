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


def call_llm(client, provider: str, prompt: str, max_tokens: int = 300) -> str:
    import time as _time
    model = (os.getenv("GROQ_MODEL", "qwen/qwen3-32b")
             if provider == "groq"
             else os.getenv("LM_STUDIO_MODEL", "qwen3.5-35b-a3b"))

    for attempt in range(3):
        try:
            if provider == "groq":
                resp = client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.0,
                    max_tokens=max_tokens,
                )
            else:
                resp = client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.0,
                    max_tokens=max_tokens,
                )
            text = resp.choices[0].message.content.strip()
            # Strip <think>...</think> — handle complete and truncated blocks
            text = re.sub(r"<think>.*?</think>\s*", "", text, flags=re.DOTALL)
            text = re.sub(r"<think>.*$", "", text, flags=re.DOTALL)  # truncated
            return text.strip()
        except Exception as e:
            if attempt < 2:
                wait = (attempt + 1) * 5
                print(f"    [!] LLM error (attempt {attempt+1}/3), retry in {wait}s: {e}")
                _time.sleep(wait)
            else:
                raise


def finbert_sentiment(title: str, content: str) -> tuple[str, float]:
    """Classify sentiment locally using FinBERT. Returns (sentiment, confidence)."""
    import torch
    from transformers import pipeline

    if not hasattr(finbert_sentiment, "_pipe"):
        device = "mps" if torch.backends.mps.is_available() else "cpu"
        print(f"  [finbert] Loading ProsusAI/finbert on {device}...")
        finbert_sentiment._pipe = pipeline(
            "text-classification",
            model="ProsusAI/finbert",
            device=device,
        )

    # FinBERT max 512 tokens — title + first ~400 chars of content
    text = f"{title}. {content[:400]}" if content else title
    result = finbert_sentiment._pipe(text, truncation=True, max_length=512)[0]
    label_map = {"positive": "bullish", "negative": "bearish", "neutral": "neutral"}
    sentiment = label_map.get(result["label"].lower(), "neutral")
    return sentiment, result["score"]


def summarize_article(client, provider: str, ticker: str, article: dict) -> str:
    """Generate an objective factual summary using Groq."""
    content = article.get("content", "")
    feed_chars = min(len(content), 1500)
    # /nothink disables Qwen3's thinking chain — avoids token truncation on short max_tokens
    nothink = " /nothink" if provider == "groq" else ""
    prompt = (
        f"以下是關於 {ticker} 的新聞：\n"
        f"標題：{article['title']}\n"
        f"{content[:feed_chars]}\n\n"
        f"請用繁體中文寫 4～6 句客觀摘要，涵蓋：主要事實與數據、事件背景與原因、"
        f"對公司或產業的潛在影響。只陳述事實，不加入投資建議或情緒判斷。{nothink}"
    )
    return call_llm(client, provider, prompt, max_tokens=1000)


def tag_article(client, provider: str, ticker: str, article: dict) -> dict:
    """Returns article dict with:
    - sentiment: bullish | bearish | neutral  (FinBERT, local)
    - confidence: float 0-1                   (FinBERT score)
    - summary: objective factual summary      (Groq)
    - reason: alias for summary               (backward compat)
    """
    content = article.get("content", "")
    no_content = not content or "PAYWALL" in content

    # 1. FinBERT sentiment (local, no API call)
    sentiment, confidence = finbert_sentiment(article["title"], "" if no_content else content)

    # 2. Groq objective summary (only when content is available)
    if no_content:
        summary = "（文章內容無法取得，請點連結查看）"
    else:
        summary = summarize_article(client, provider, ticker, article)

    return {**article, "sentiment": sentiment, "confidence": confidence,
            "summary": summary, "reason": summary}


def summarize_ticker(client, provider: str, ticker: str,
                     tagged: list[dict]) -> str:
    bullish = [a for a in tagged if a["sentiment"] == "bullish"]
    bearish = [a for a in tagged if a["sentiment"] == "bearish"]
    neutral = [a for a in tagged if a["sentiment"] == "neutral"]

    bull_reasons = "\n".join(f"- {a['reason']}" for a in bullish[:5])
    bear_reasons = "\n".join(f"- {a['reason']}" for a in bearish[:5])

    prompt = (
        f"{ticker} 新聞分析 — 共 {len(tagged)} 篇文章：\n"
        f"看多 {len(bullish)} 篇、看空 {len(bearish)} 篇、中性 {len(neutral)} 篇\n\n"
        f"主要看多訊號：\n{bull_reasons or '（無）'}\n\n"
        f"主要看空訊號：\n{bear_reasons or '（無）'}\n\n"
        f"請用繁體中文寫出詳細的整體市場情緒總結（至少 200 字），涵蓋：\n"
        f"1. 目前主要催化劑與利多訊號\n"
        f"2. 主要風險與利空因素\n"
        f"3. 整體投資展望與操作建議"
    )
    return call_llm(client, provider, prompt, max_tokens=2000)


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


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("tickers", nargs="+")
    parser.add_argument("--limit", type=int, default=None,
                        help="Max articles to analyze (for testing)")
    parser.add_argument("--provider", choices=["groq", "lmstudio"],
                        default="groq")
    return parser.parse_args()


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
            if args.provider == "groq" and i < len(articles):
                time.sleep(12)

        print(f"\n  Generating summary...")
        summary = summarize_ticker(client, args.provider, ticker, tagged)
        print(f"\n  {summary[:200]}...")

        out = write_analysis(ticker, args.provider, tagged, summary)
        print(f"\n  Saved: {out}")
