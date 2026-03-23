# Stock Monitor System Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 自動監控 watchlist 股票新聞與 SEC 財報，Line 即時通知 + 每日 Email 彙整。

**Architecture:** monitor.py 每 5 分鐘輪詢 Finviz 新聞與 SEC EDGAR RSS，發現新內容即以 Groq qwen3-32b 分析，透過 Line Notify 即時推送；每天 00:00 UTC（台灣 08:00）由 daily_digest.py 生成昨日報告並寄 Email。

**Tech Stack:** Python 3, requests, beautifulsoup4, feedparser, groq, python-dotenv, smtplib（內建）

**Watchlist 來源：** `../stock_watchlist/portfolio.json`（共用，不另建 watchlist.json）

---

## Task 1: seen state files

> watchlist 直接讀 `stock_watchlist/portfolio.json`，不另建 watchlist.json。

**Files:**
- Create: `seen_urls.json`
- Create: `seen_filings.json`
- Create: `daily_log.json`

**Step 1: 建立空白 state files**

```bash
echo '{}' > seen_urls.json
echo '{}' > seen_filings.json
echo '{}' > daily_log.json
```

**Step 2: Commit**

```bash
git add seen_urls.json seen_filings.json daily_log.json
git commit -m "feat: add monitor state files"
```

---

## Task 2: notify.py — Line + Email 通知

**Files:**
- Create: `notify.py`

**Step 1: 安裝 feedparser**

```bash
pip install feedparser
```

**Step 2: 實作 notify.py**

```python
"""
notify.py — Line Notify + Gmail SMTP 通知模組
"""
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests
from dotenv import load_dotenv

load_dotenv()


def send_line(message: str) -> bool:
    """推送 Line Notify 訊息，回傳是否成功。"""
    token = os.getenv("LINE_NOTIFY_TOKEN")
    if not token:
        print("[notify] LINE_NOTIFY_TOKEN 未設定，跳過 Line 通知")
        return False
    resp = requests.post(
        "https://notify-api.line.me/api/notify",
        headers={"Authorization": f"Bearer {token}"},
        data={"message": message},
        timeout=10,
    )
    ok = resp.status_code == 200
    if not ok:
        print(f"[notify] Line 失敗：{resp.status_code} {resp.text}")
    return ok


def send_email(subject: str, html_body: str) -> bool:
    """透過 Gmail SMTP 寄送 HTML Email，回傳是否成功。"""
    gmail_user = os.getenv("GMAIL_USER")
    gmail_password = os.getenv("GMAIL_APP_PASSWORD")
    to_email = os.getenv("NOTIFY_EMAIL")

    if not all([gmail_user, gmail_password, to_email]):
        print("[notify] Gmail 環境變數未完整設定，跳過 Email")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = gmail_user
    msg["To"] = to_email
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
            server.login(gmail_user, gmail_password)
            server.sendmail(gmail_user, to_email, msg.as_string())
        return True
    except Exception as e:
        print(f"[notify] Email 失敗：{e}")
        return False


def format_news_line(ticker: str, title: str, sentiment: str, reason: str,
                     url: str, date: str) -> str:
    """格式化新聞 Line 訊息。"""
    emoji = {"bullish": "🟢", "bearish": "🔴", "neutral": "⚪"}.get(
        sentiment.lower(), "⚪"
    )
    return (
        f"\n[新聞] {ticker}\n"
        f"標題：{title[:60]}\n"
        f"情緒：{emoji} {sentiment.upper()}\n"
        f"原因：{reason[:80]}\n"
        f"時間：{date}\n"
        f"連結：{url}"
    )


def format_filing_line(ticker: str, form: str, period: str, summary: str) -> str:
    """格式化財報 Line 訊息。"""
    return (
        f"\n[財報] {ticker} {form}\n"
        f"期間：{period}\n"
        f"重點：{summary[:150]}"
    )
```

**Step 3: 測試 Line（需先設定 .env）**

在 `.env` 加入：
```
LINE_NOTIFY_TOKEN=your_token_here
GMAIL_USER=you@gmail.com
GMAIL_APP_PASSWORD=your_app_password
NOTIFY_EMAIL=you@gmail.com
```

```bash
python3 -c "
from notify import send_line
send_line('測試通知：股票監控系統啟動')
"
```
Expected: Line 收到測試訊息

**Step 4: Commit**

```bash
git add notify.py
git commit -m "feat: add Line Notify and Gmail SMTP notifier"
```

---

## Task 3: fetch_filings.py — SEC EDGAR 財報抓取

**Files:**
- Create: `fetch_filings.py`

**Step 1: 實作 fetch_filings.py**

```python
"""
fetch_filings.py — 從 SEC EDGAR 抓取最新 8-K / 10-Q，解析關鍵段落。

Usage:
    python fetch_filings.py ONDS
    python fetch_filings.py ONDS --forms 8-K
"""
import re
import sys
import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

HEADERS = {"User-Agent": "stock-monitor contact@example.com"}
EDGAR_BASE = "https://www.sec.gov"


def get_cik(ticker: str) -> str | None:
    """ticker → CIK（10 位數字串）"""
    url = f"https://efts.sec.gov/LATEST/search-index?q=%22{ticker}%22&forms=10-Q&dateRange=custom&startdt=2024-01-01"
    r = requests.get(url, headers=HEADERS, timeout=10)
    hits = r.json().get("hits", {}).get("hits", [])
    for hit in hits:
        ciks = hit["_source"].get("ciks", [])
        names = hit["_source"].get("display_names", [""])
        if ciks and ticker.upper() in str(names).upper():
            return ciks[0].lstrip("0")
    return None


def get_rss_filings(cik: str, forms: str = "8-K,10-Q,10-K") -> list[dict]:
    """取得該公司最新 filings RSS，回傳 list of {form, date, accession, url}"""
    url = (
        f"{EDGAR_BASE}/cgi-bin/browse-edgar"
        f"?action=getcompany&CIK={cik}&type={forms}"
        f"&dateb=&owner=include&count=10&output=atom"
    )
    r = requests.get(url, headers=HEADERS, timeout=10)
    root = ET.fromstring(r.content)
    ns = {"atom": "http://www.w3.org/2005/Atom"}

    filings = []
    for entry in root.findall("atom:entry", ns):
        title = entry.findtext("atom:title", "", ns)
        updated = entry.findtext("atom:updated", "", ns)[:10]
        link = entry.find("atom:link", ns)
        href = link.get("href", "") if link is not None else ""
        # accession number from URL
        acc = re.search(r"(\d{18})", href.replace("-", ""))
        accession = acc.group(1) if acc else href
        form = title.split(" ")[0] if title else "UNKNOWN"
        filings.append({"form": form, "date": updated,
                        "accession": accession, "index_url": href})
    return filings


def fetch_filing_text(index_url: str) -> str:
    """從 filing index 頁面找到主要 HTM 文件並抓取文字。"""
    r = requests.get(index_url, headers=HEADERS, timeout=15)
    soup = BeautifulSoup(r.text, "html.parser")

    # 找主要文件連結（.htm / .html）
    doc_url = None
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.endswith((".htm", ".html")) and "ex" not in href.lower():
            doc_url = EDGAR_BASE + href if href.startswith("/") else href
            break

    if not doc_url:
        return ""

    r2 = requests.get(doc_url, headers=HEADERS, timeout=30)
    soup2 = BeautifulSoup(r2.text, "html.parser")
    return soup2.get_text(separator="\n", strip=True)


def extract_key_sections(text: str) -> str:
    """
    從完整財報文字中提取關鍵段落：
    - 財務數字摘要（Balance Sheet / Income Statement）
    - MD&A
    - Guidance / Outlook
    上限約 12,000 tokens（~48,000 chars）
    """
    lines = text.splitlines()
    sections = []
    MAX_CHARS = 48_000

    def find_section(keywords: list[str], max_lines: int = 300) -> str:
        for i, line in enumerate(lines):
            if any(kw.lower() in line.lower() for kw in keywords):
                chunk = "\n".join(lines[i: i + max_lines])
                return chunk[:12_000]
        return ""

    # 財務報表
    fin = find_section(
        ["condensed consolidated statement", "consolidated statement of operations",
         "results of operations"], 200)
    if fin:
        sections.append("=== FINANCIAL STATEMENTS ===\n" + fin)

    # MD&A
    mda = find_section(
        ["management's discussion", "management discussion"], 400)
    if mda:
        sections.append("=== MD&A ===\n" + mda)

    # Guidance / Outlook
    guidance = find_section(
        ["outlook", "guidance", "fiscal year 20", "revenue target"], 100)
    if guidance:
        sections.append("=== GUIDANCE / OUTLOOK ===\n" + guidance)

    result = "\n\n".join(sections)
    return result[:MAX_CHARS]


def analyze_filing(ticker: str, form: str, period: str, text: str) -> str:
    """用 Groq 分析財報關鍵段落，回傳繁體中文摘要。"""
    import os
    from groq import Groq

    client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    model = os.getenv("GROQ_MODEL", "qwen/qwen3-32b")

    prompt = (
        f"以下是 {ticker} 的 {form}（期間：{period}）關鍵段落：\n\n"
        f"{text[:10000]}\n\n"
        f"請用繁體中文，3 句話總結：\n"
        f"1. 主要財務數字（營收、EPS、現金）\n"
        f"2. 管理層對業務的說明\n"
        f"3. 未來展望或 guidance\n"
        f"每句話以數字開頭，簡潔有力。"
    )

    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=400,
    )
    return resp.choices[0].message.content.strip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("ticker")
    parser.add_argument("--forms", default="8-K,10-Q,10-K")
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()

    cik = get_cik(args.ticker)
    if not cik:
        print(f"找不到 {args.ticker} 的 CIK")
        sys.exit(1)

    print(f"{args.ticker} CIK: {cik}")
    filings = get_rss_filings(cik, args.forms)[:args.limit]

    for f in filings:
        print(f"\n{f['form']} | {f['date']} | {f['accession']}")
        text = fetch_filing_text(f["index_url"])
        if not text:
            print("  無法取得文件內容")
            continue
        key = extract_key_sections(text)
        print(f"  擷取關鍵段落：{len(key)} chars")
        summary = analyze_filing(args.ticker, f["form"], f["date"], key)
        print(f"  分析結果：{summary}")
```

**Step 2: 測試 fetch_filings**

```bash
python3 fetch_filings.py ONDS --limit 1
```
Expected: 印出 CIK、最新 filing 資訊、摘要 3 句話

**Step 3: Commit**

```bash
git add fetch_filings.py
git commit -m "feat: add SEC EDGAR filing fetcher with key section extraction"
```

---

## Task 4: monitor.py — 主監控程式

**Files:**
- Create: `monitor.py`

**Step 1: 實作 monitor.py**

```python
"""
monitor.py — 主監控程式，每 5 分鐘掃描 Finviz 新聞與 SEC 財報。

Usage:
    python3 monitor.py              # 正式執行（無限迴圈）
    python3 monitor.py --once       # 只跑一次（測試用）
"""
import json
import time
import argparse
import datetime
from pathlib import Path

from dotenv import load_dotenv

from scrape_news import fetch_finviz_news, fetch_article_content
from analyze_news import make_llm_client, tag_article
from fetch_filings import get_cik, get_rss_filings, fetch_filing_text, extract_key_sections, analyze_filing
from notify import send_line, format_news_line, format_filing_line

load_dotenv()

BASE = Path(__file__).parent
WATCHLIST    = BASE / "../stock_watchlist/portfolio.json"  # 共用 watchlist
SEEN_URLS    = BASE / "seen_urls.json"
SEEN_FILINGS = BASE / "seen_filings.json"
DAILY_LOG   = BASE / "daily_log.json"

POLL_INTERVAL = 300  # 5 分鐘


def load_json(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    return {}


def save_json(path: Path, data: dict):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def log_daily(entry: dict):
    """將事件寫入 daily_log.json。"""
    today = datetime.date.today().isoformat()
    log = load_json(DAILY_LOG)
    log.setdefault(today, []).append(entry)
    save_json(DAILY_LOG, log)


def scan_news(ticker: str, seen: dict, client) -> dict:
    """掃描 Finviz 新文章，分析後推 Line，回傳更新後的 seen dict。"""
    try:
        articles = fetch_finviz_news(ticker)
    except Exception as e:
        print(f"  [news] {ticker} 抓取失敗：{e}")
        return seen

    new_articles = [a for a in articles if a["url"] not in seen.get(ticker, [])]
    if not new_articles:
        return seen

    print(f"  [news] {ticker} 發現 {len(new_articles)} 篇新文章")
    seen.setdefault(ticker, [])

    for article in new_articles:
        # 抓文章內容
        content = fetch_article_content(article["url"])
        article["content"] = content

        # 跳過 paywall
        if not content or "PAYWALL" in content:
            seen[ticker].append(article["url"])
            continue

        # LLM 分析
        try:
            result = tag_article(client, "groq", ticker, article)
        except Exception as e:
            print(f"    [analyze] 失敗：{e}")
            seen[ticker].append(article["url"])
            continue

        # Line 通知
        msg = format_news_line(
            ticker=ticker,
            title=article["title"],
            sentiment=result["sentiment"],
            reason=result["reason"],
            url=article["url"],
            date=article.get("date", ""),
        )
        send_line(msg)

        # 寫入 daily log
        log_daily({
            "type": "news", "ticker": ticker,
            "title": article["title"], "sentiment": result["sentiment"],
            "reason": result["reason"], "url": article["url"],
            "date": article.get("date", ""),
        })

        seen[ticker].append(article["url"])

    # 只保留最近 200 筆 URL（避免檔案無限增長）
    seen[ticker] = seen[ticker][-200:]
    return seen


def scan_filings(ticker: str, seen: dict) -> dict:
    """掃描 SEC 新財報，分析後推 Line，回傳更新後的 seen dict。"""
    cik = get_cik(ticker)
    if not cik:
        print(f"  [filings] 找不到 {ticker} CIK，跳過")
        return seen

    try:
        filings = get_rss_filings(cik, forms="8-K,10-Q,10-K")
    except Exception as e:
        print(f"  [filings] {ticker} RSS 失敗：{e}")
        return seen

    seen.setdefault(ticker, [])
    new_filings = [f for f in filings if f["accession"] not in seen[ticker]]

    if not new_filings:
        return seen

    print(f"  [filings] {ticker} 發現 {len(new_filings)} 份新財報")

    for filing in new_filings:
        text = fetch_filing_text(filing["index_url"])
        if not text:
            seen[ticker].append(filing["accession"])
            continue

        key = extract_key_sections(text)
        try:
            summary = analyze_filing(ticker, filing["form"], filing["date"], key)
        except Exception as e:
            print(f"    [analyze] 財報分析失敗：{e}")
            seen[ticker].append(filing["accession"])
            continue

        msg = format_filing_line(
            ticker=ticker,
            form=filing["form"],
            period=filing["date"],
            summary=summary,
        )
        send_line(msg)

        log_daily({
            "type": "filing", "ticker": ticker,
            "form": filing["form"], "date": filing["date"],
            "summary": summary,
        })

        seen[ticker].append(filing["accession"])

    seen[ticker] = seen[ticker][-50:]
    return seen


def run_once():
    """執行一輪掃描（所有 ticker）。"""
    # portfolio.json 是 list of {ticker, ...}，取出 ticker 清單
    portfolio = json.loads(WATCHLIST.read_text()) if WATCHLIST.exists() else []
    watchlist = [h["ticker"] for h in portfolio]
    seen_urls = load_json(SEEN_URLS)
    seen_filings = load_json(SEEN_FILINGS)
    client = make_llm_client("groq")

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    print(f"\n[{now}] 掃描 {len(watchlist)} 支股票：{', '.join(watchlist)}")

    for ticker in watchlist:
        seen_urls = scan_news(ticker, seen_urls, client)
        seen_filings = scan_filings(ticker, seen_filings)

    save_json(SEEN_URLS, seen_urls)
    save_json(SEEN_FILINGS, seen_filings)
    print(f"  完成")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="只跑一次後退出")
    args = parser.parse_args()

    if args.once:
        run_once()
        return

    print("股票監控啟動，每 5 分鐘掃描一次。Ctrl+C 停止。")
    while True:
        try:
            run_once()
        except KeyboardInterrupt:
            print("\n停止監控")
            break
        except Exception as e:
            print(f"[error] 非預期錯誤：{e}")
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
```

**Step 2: 測試一次掃描**

```bash
python3 monitor.py --once
```
Expected: 印出掃描結果，Line 收到新文章通知（若有新文章）

**Step 3: Commit**

```bash
git add monitor.py
git commit -m "feat: add main monitor with Finviz + SEC polling loop"
```

---

## Task 5: daily_digest.py — 每日 Email 彙整

**Files:**
- Create: `daily_digest.py`

**Step 1: 實作 daily_digest.py**

```python
"""
daily_digest.py — 每日彙整昨日新聞與財報，寄送 HTML Email。

Usage:
    python3 daily_digest.py          # 彙整昨日資料
    python3 daily_digest.py --today  # 彙整今日資料（測試用）
"""
import json
import argparse
import datetime
from pathlib import Path

from dotenv import load_dotenv
from analyze_news import make_llm_client, call_llm
from notify import send_email

load_dotenv()

BASE = Path(__file__).parent
DAILY_LOG = BASE / "daily_log.json"


def load_day(date_str: str) -> list[dict]:
    """讀取指定日期的 daily_log 紀錄。"""
    log = json.loads(DAILY_LOG.read_text()) if DAILY_LOG.exists() else {}
    return log.get(date_str, [])


def build_ticker_summary(ticker: str, entries: list[dict],
                         client, provider: str) -> str:
    """用 Groq 生成單一 ticker 的每日總結。"""
    news = [e for e in entries if e["type"] == "news"]
    filings = [e for e in entries if e["type"] == "filing"]

    bull = sum(1 for e in news if e["sentiment"] == "bullish")
    bear = sum(1 for e in news if e["sentiment"] == "bearish")
    neut = sum(1 for e in news if e["sentiment"] == "neutral")

    bull_reasons = "\n".join(f"- {e['reason']}" for e in news
                             if e["sentiment"] == "bullish")[:500]
    bear_reasons = "\n".join(f"- {e['reason']}" for e in news
                             if e["sentiment"] == "bearish")[:300]
    filing_summaries = "\n".join(
        f"- {e['form']} ({e['date']}): {e['summary']}" for e in filings
    )

    prompt = (
        f"{ticker} 昨日摘要：\n"
        f"新聞：{len(news)} 篇（{bull} 看多 / {bear} 看空 / {neut} 中性）\n"
        f"財報：{len(filings)} 份\n\n"
        + (f"看多訊號：\n{bull_reasons}\n\n" if bull_reasons else "")
        + (f"看空訊號：\n{bear_reasons}\n\n" if bear_reasons else "")
        + (f"財報重點：\n{filing_summaries}\n\n" if filing_summaries else "")
        + "請用繁體中文，2 句話總結昨日整體狀況與投資展望。"
    )

    return call_llm(client, provider, prompt, max_tokens=300)


def build_html(date_str: str, entries: list[dict],
               summaries: dict[str, str]) -> str:
    """生成 HTML Email 內容。"""
    tickers = sorted(set(e["ticker"] for e in entries))

    rows = ""
    for ticker in tickers:
        ticker_entries = [e for e in entries if e["ticker"] == ticker]
        news = [e for e in ticker_entries if e["type"] == "news"]
        filings = [e for e in ticker_entries if e["type"] == "filing"]
        bull = sum(1 for e in news if e["sentiment"] == "bullish")
        bear = sum(1 for e in news if e["sentiment"] == "bearish")
        summary = summaries.get(ticker, "")

        news_html = "".join(
            f'<li><b style="color:{"green" if e["sentiment"]=="bullish" else "red" if e["sentiment"]=="bearish" else "gray"}">'
            f'{e["sentiment"].upper()}</b> {e["title"][:70]}</li>'
            for e in news[:10]
        )
        filing_html = "".join(
            f'<li><b>{e["form"]}</b> {e["summary"][:100]}</li>'
            for e in filings
        )

        rows += f"""
        <tr>
          <td style="padding:16px;vertical-align:top;border-bottom:1px solid #eee">
            <h2 style="margin:0 0 8px">{ticker}</h2>
            <p style="color:#666;margin:0 0 8px">
              新聞 {len(news)} 篇：🟢 {bull} 看多 / 🔴 {bear} 看空
              {f'｜財報 {len(filings)} 份' if filings else ''}
            </p>
            <p style="background:#f5f5f5;padding:8px;border-radius:4px">{summary}</p>
            {'<ul style="margin:8px 0;padding-left:20px">' + news_html + '</ul>' if news_html else ''}
            {'<ul style="margin:8px 0;padding-left:20px">' + filing_html + '</ul>' if filing_html else ''}
          </td>
        </tr>
        """

    return f"""
    <html><body style="font-family:sans-serif;max-width:700px;margin:auto">
      <h1 style="background:#1a1a2e;color:white;padding:16px;margin:0">
        股票監控日報 — {date_str}
      </h1>
      <table style="width:100%;border-collapse:collapse">
        {rows if rows else '<tr><td style="padding:16px;color:#999">昨日無新消息</td></tr>'}
      </table>
      <p style="color:#999;font-size:12px;padding:16px">由 stock-monitor 自動生成</p>
    </body></html>
    """


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--today", action="store_true", help="使用今日資料（測試）")
    args = parser.parse_args()

    target = (datetime.date.today() if args.today
              else datetime.date.today() - datetime.timedelta(days=1))
    date_str = target.isoformat()

    entries = load_day(date_str)
    print(f"[digest] {date_str}：{len(entries)} 筆紀錄")

    if not entries:
        print("[digest] 無資料，寄送空白報告")
        html = build_html(date_str, [], {})
        send_email(f"[股票監控] {date_str} 每日報告（無新消息）", html)
        return

    client = make_llm_client("groq")
    tickers = sorted(set(e["ticker"] for e in entries))
    summaries = {}
    for ticker in tickers:
        ticker_entries = [e for e in entries if e["ticker"] == ticker]
        summaries[ticker] = build_ticker_summary(ticker, ticker_entries,
                                                  client, "groq")
        print(f"  {ticker}: {summaries[ticker][:60]}...")

    html = build_html(date_str, entries, summaries)
    ok = send_email(f"[股票監控] {date_str} 每日報告", html)
    print(f"[digest] Email {'發送成功' if ok else '發送失敗'}")


if __name__ == "__main__":
    main()
```

**Step 2: 測試（使用今日資料）**

```bash
python3 daily_digest.py --today
```
Expected: 信箱收到 HTML 格式的每日報告

**Step 3: Commit**

```bash
git add daily_digest.py
git commit -m "feat: add daily digest with HTML email report"
```

---

## Task 6: Google Cloud VM 部署

**Files:**
- Create: `deploy/setup.sh`

**Step 1: 建立 setup.sh**

```bash
#!/bin/bash
# Google Cloud e2-micro 部署腳本
# 在 VM 上執行：bash setup.sh

set -e

# 安裝依賴
sudo apt-get update -qq
sudo apt-get install -y python3-pip python3-venv git

# 建立虛擬環境
python3 -m venv venv
source venv/bin/activate
pip install requests beautifulsoup4 feedparser groq python-dotenv

# 設定 crontab（每天 00:00 UTC = 台灣 08:00 寄 Email）
(crontab -l 2>/dev/null; echo "0 0 * * * cd $(pwd) && venv/bin/python3 daily_digest.py >> logs/digest.log 2>&1") | crontab -

# 建立 logs 目錄
mkdir -p logs

echo "部署完成！執行以下指令啟動監控："
echo "  nohup venv/bin/python3 monitor.py >> logs/monitor.log 2>&1 &"
```

**Step 2: 部署步驟（在 Google Cloud VM 上執行）**

```bash
# 1. 在 GCP Console 建立 e2-micro VM（us-central1，Ubuntu 22.04）
#    防火牆規則：開放 TCP 8050（Dash 儀表板用）
# 2. SSH 進入 VM

# 3. clone 兩個專案（需在同一層目錄）
git clone <stock_watchlist-repo-url> stock_watchlist
git clone <browser_research-repo-url> browser_research

# 目錄結構：
# ~/stock_watchlist/portfolio.json  ← watchlist 來源
# ~/browser_research/monitor.py     ← 讀 ../stock_watchlist/portfolio.json

# 4. 設定 .env
cd browser_research
cp .env.example .env
nano .env

# 5. 執行 setup
bash deploy/setup.sh

# 6. 啟動監控（背景）
nohup venv/bin/python3 monitor.py >> logs/monitor.log 2>&1 &

# 7. 啟動 Dash 儀表板（背景，對外開放）
cd ../stock_watchlist
nohup python3 app.py >> ../browser_research/logs/dashboard.log 2>&1 &
# 瀏覽器打開 http://<VM外部IP>:8050
```

**Step 3: Commit**

```bash
mkdir -p deploy
git add deploy/setup.sh
git commit -m "feat: add GCP deployment setup script"
```

---

## Task 7: .env.example

**Files:**
- Create: `.env.example`

**Step 1: 建立 .env.example**

```bash
# Groq API
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=qwen/qwen3-32b

# Line Notify
LINE_NOTIFY_TOKEN=your_line_notify_token

# Gmail（需開啟兩步驟驗證並建立 App Password）
GMAIL_USER=you@gmail.com
GMAIL_APP_PASSWORD=your_16_char_app_password
NOTIFY_EMAIL=recipient@gmail.com
```

**Step 2: 確認 .env 在 .gitignore 中**

```bash
grep ".env" .gitignore || echo ".env" >> .gitignore
```

**Step 3: Commit**

```bash
git add .env.example .gitignore
git commit -m "chore: add .env.example and ensure .env is gitignored"
```

---

## 完成驗收清單

- [ ] `python3 monitor.py --once` 正常掃描，Line 收到新文章通知
- [ ] `python3 fetch_filings.py ONDS` 正確抓取並分析最新財報
- [ ] `python3 daily_digest.py --today` 信箱收到 HTML 日報
- [ ] GCP VM 上 `monitor.py` 背景執行中
- [ ] crontab 設定正確，每天 00:00 UTC 觸發 digest
