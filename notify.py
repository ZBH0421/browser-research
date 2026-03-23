"""
notify.py — Telegram + Resend Email 通知模組
"""
import os

import requests
from dotenv import load_dotenv

load_dotenv()


def send_telegram(message: str) -> bool:
    """推送 Telegram Bot 訊息，超過 4000 字元自動分段。回傳是否全部成功。"""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("[notify] TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID 未設定，跳過 Telegram 通知")
        return False

    # Split into chunks of ≤4000 chars at newline boundaries
    chunks = []
    while len(message) > 4000:
        cut = message.rfind("\n", 0, 4000)
        if cut == -1:
            cut = 4000
        chunks.append(message[:cut])
        message = message[cut:].lstrip("\n")
    chunks.append(message)

    success = True
    for chunk in chunks:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": chunk},
            timeout=10,
        )
        if resp.status_code != 200:
            print(f"[notify] Telegram 失敗：{resp.status_code} {resp.text}")
            success = False
    return success


def send_email(subject: str, html_body: str) -> bool:
    """透過 Resend API 寄送 HTML Email，回傳是否成功。"""
    api_key = os.getenv("RESEND_API_KEY")
    from_email = os.getenv("RESEND_FROM")
    to_email = os.getenv("NOTIFY_EMAIL")

    if not all([api_key, from_email, to_email]):
        print("[notify] Resend 環境變數未完整設定，跳過 Email")
        return False

    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"from": from_email, "to": [to_email], "subject": subject, "html": html_body},
        timeout=30,
    )
    ok = resp.status_code in (200, 201)
    if not ok:
        print(f"[notify] Email 失敗：{resp.status_code} {resp.text}")
    return ok


def format_news_line(ticker: str, title: str, sentiment: str, reason: str,
                     url: str, date: str, confidence: float = 0.0,
                     source: str = "") -> str:
    """格式化新聞 Telegram 訊息。"""
    emoji = {"bullish": "🟢", "bearish": "🔴", "neutral": "⚪"}.get(
        sentiment.lower(), "⚪"
    )
    conf_str = f" ({confidence:.0%})" if confidence else ""
    _labels = {"finviz": "FINVIZ", "alphavantage": "AV",
               "finnhub": "FINNHUB", "yahoo": "YAHOO"}
    source_tag = f"/{_labels.get(source.lower(), source.upper())}" if source else ""
    return (
        f"[新聞{source_tag}] {ticker}\n"
        f"標題：{title[:60]}\n"
        f"情緒：{emoji} {sentiment.upper()}{conf_str}\n"
        f"摘要：{reason}\n"
        f"時間：{date}\n"
        f"連結：{url}"
    )


def format_filing_line(ticker: str, form: str, period: str, summary: str) -> str:
    """格式化財報 Telegram 訊息。"""
    return (
        f"[財報] {ticker} {form}\n"
        f"期間：{period}\n"
        f"重點：{summary}"
    )
