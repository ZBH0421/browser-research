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
    if not DAILY_LOG.exists():
        return []
    log = json.loads(DAILY_LOG.read_text())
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
