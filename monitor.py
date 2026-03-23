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

from analyze_news import make_llm_client, tag_article
from fetch_filings import (get_cik, get_rss_filings, fetch_filing_text,
                           extract_key_sections, analyze_filing,
                           analyze_filing_notebooklm)
from fetch_av_news import fetch_and_group
from fetch_finnhub_news import fetch_finnhub_news
from fetch_yf_news import fetch_yf_news
from notify import send_telegram, format_news_line, format_filing_line
from sqlite_store import (init_db, load_all_seen, insert_urls,
                          ticker_is_initialized, cleanup_old_urls,
                          title_is_seen, insert_title_hashes, normalize_url)

BASE = Path(__file__).parent

load_dotenv(BASE / ".env")
WATCHLIST     = BASE / "../stockwatchlist/portfolio.json"
SEEN_FILINGS  = BASE / "seen_filings.json"
DAILY_LOG     = BASE / "daily_log.json"

POLL_INTERVAL      = 300  # 5 分鐘
AV_SCAN_EVERY      = 72   # 每 72 cycle = 每 6 小時跑一次 AV（4次/天 × 4批 = 16次 < 25次限制）
FINNHUB_SCAN_EVERY = 6    # 每 6 cycle = 每 30 分鐘跑一次 Finnhub（遠低於 60 calls/min 限制）
YF_SCAN_EVERY      = 3    # 每 3 cycle = 每 15 分鐘跑一次 Yahoo Finance（無 API 限制）


def load_json(path: Path) -> dict | list:
    if path.exists():
        return json.loads(path.read_text())
    return {}


def save_json(path: Path, data: dict):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def log_daily(entry: dict):
    today = datetime.date.today().isoformat()
    log = load_json(DAILY_LOG)
    if isinstance(log, dict):
        log.setdefault(today, []).append(entry)
    save_json(DAILY_LOG, log)


def scan_news(ticker: str, all_seen: set, client) -> list:
    """掃描 Finviz 新文章，分析後推 Telegram。回傳本次新增的 URL list。"""
    import scrape_news as sn
    fetch_news = getattr(sn, "fetch_finviz_news", None)
    fetch_content = (
        getattr(sn, "fetch_article_content", None)
        or getattr(sn, "fetch_article", None)
        or getattr(sn, "fetch_content", None)
    )

    if not fetch_news:
        print(f"  [news] scrape_news.py 缺少 fetch_finviz_news 函式")
        return []

    try:
        articles = fetch_news(ticker)
    except Exception as e:
        print(f"  [news] {ticker} 抓取失敗：{e}")
        return []

    # Silent init: first time seeing this ticker
    if not ticker_is_initialized(ticker):
        urls = [a["url"] for a in articles]
        insert_urls(ticker, urls)
        print(f"  [init] {ticker} 初始化 {len(urls)} 篇（靜默，不發通知）")
        return []  # empty = no notifications; caller must not re-insert

    new_articles = [a for a in articles
                    if normalize_url(a["url"]) not in all_seen
                    and not title_is_seen(a["title"])]
    if not new_articles:
        return []

    print(f"  [news] {ticker} 發現 {len(new_articles)} 篇新文章")
    new_urls = []

    for article in new_articles:
        if fetch_content:
            try:
                result_content = fetch_content(article["url"])
                article["content"] = result_content[0] if isinstance(result_content, tuple) else result_content
            except Exception:
                article["content"] = ""

        # Always go through tag_article — handles paywall internally via FinBERT+Groq
        try:
            result = tag_article(client, "groq", ticker, article)
            if article.get("content"):  # only sleep when Groq was called
                time.sleep(12)
        except Exception as e:
            print(f"    [analyze] 失敗：{e}")
            new_urls.append(article["url"])
            continue

        msg = format_news_line(
            ticker=ticker,
            title=article["title"],
            sentiment=result["sentiment"],
            reason=result.get("summary", ""),
            url=article["url"],
            date=article.get("datetime_str", ""),
            confidence=result.get("confidence", 0.0),
            source="finviz",
        )
        send_telegram(msg)
        log_daily({
            "type": "news", "source": "finviz", "ticker": ticker,
            "title": article["title"], "sentiment": result["sentiment"],
            "summary": result.get("summary", ""), "url": article["url"],
            "date": article.get("datetime_str", ""),
        })
        new_urls.append(article["url"])

    if new_urls:
        insert_title_hashes(ticker, [a["title"] for a in new_articles if a["url"] in new_urls])
    return new_urls


def scan_news_av(watchlist: list[str], all_seen: set, client) -> list[str]:
    """
    Single AV API call for all tickers. Process new articles through
    FinBERT + Groq pipeline and send Telegram. Returns list of new URLs.
    """
    try:
        grouped = fetch_and_group(watchlist)
    except RuntimeError as e:
        print(f"  [av] 跳過：{e}")
        return []
    except Exception as e:
        print(f"  [av] 抓取失敗：{e}")
        return []

    # Silent init: if __av__ has never been seen, mark all current articles as seen
    av_initialized = ticker_is_initialized("__av__")
    all_av_urls = [a["url"] for articles in grouped.values() for a in articles]
    if not av_initialized:
        # Insert sentinel to mark as initialized even when 0 articles returned
        insert_urls("__av__", all_av_urls or ["__av__:initialized"])
        print(f"  [av] 初始化 {len(all_av_urls)} 篇（靜默，不發通知）")
        return []

    new_urls = []
    for ticker, articles in grouped.items():
        ticker_new = [a for a in articles
                      if normalize_url(a["url"]) not in all_seen
                      and not title_is_seen(a["title"])]
        if not ticker_new:
            continue
        print(f"  [av] {ticker} 發現 {len(ticker_new)} 篇新文章")

        for article in ticker_new:
            try:
                result = tag_article(client, "groq", ticker, article)
                if result.get("summary") != "（文章內容無法取得，請點連結查看）":
                    time.sleep(12)
            except Exception as e:
                print(f"    [av] 分析失敗：{e}")
                new_urls.append(article["url"])
                continue

            msg = format_news_line(
                ticker=ticker,
                title=article["title"],
                sentiment=result["sentiment"],
                reason=result.get("summary", ""),
                url=article["url"],
                date=article.get("datetime_str", ""),
                confidence=result.get("confidence", 0.0),
                source="alphavantage",
            )
            send_telegram(msg)
            log_daily({
                "type": "news", "source": "alphavantage",
                "ticker": ticker, "title": article["title"],
                "sentiment": result["sentiment"],
                "summary": result.get("summary", ""),
                "url": article["url"],
                "date": article.get("datetime_str", ""),
            })
            new_urls.append(article["url"])

    if new_urls:
        insert_title_hashes("__av__", [a["title"] for a in
                             [art for arts in grouped.values() for art in arts]
                             if a["url"] in new_urls])
    return new_urls


def scan_news_finnhub(ticker: str, all_seen: set, client) -> list:
    """掃描 Finnhub 新文章，分析後推 Telegram。回傳本次新增的 URL list。"""
    try:
        articles = fetch_finnhub_news(ticker, days_back=2)
    except RuntimeError as e:
        print(f"  [finnhub] {ticker} 跳過：{e}")
        return []
    except Exception as e:
        print(f"  [finnhub] {ticker} 抓取失敗：{e}")
        return []

    if not ticker_is_initialized(f"__fh_{ticker}__"):
        urls = [a["url"] for a in articles]
        insert_urls(f"__fh_{ticker}__", urls or [f"__fh_{ticker}__:initialized"])
        insert_title_hashes(f"__fh_{ticker}__", [a["title"] for a in articles])
        print(f"  [finnhub] {ticker} 初始化 {len(urls)} 篇（靜默，不發通知）")
        return []

    new_articles = [a for a in articles
                    if normalize_url(a["url"]) not in all_seen
                    and not title_is_seen(a["title"])]
    if not new_articles:
        return []

    print(f"  [finnhub] {ticker} 發現 {len(new_articles)} 篇新文章")
    new_urls = []

    for article in new_articles:
        try:
            result = tag_article(client, "groq", ticker, article)
            if article.get("content"):
                time.sleep(12)
        except Exception as e:
            print(f"    [finnhub] 分析失敗：{e}")
            new_urls.append(article["url"])
            continue

        msg = format_news_line(
            ticker=ticker,
            title=article["title"],
            sentiment=result["sentiment"],
            reason=result.get("summary", ""),
            url=article["url"],
            date=article.get("datetime_str", ""),
            confidence=result.get("confidence", 0.0),
            source="finnhub",
        )
        send_telegram(msg)
        log_daily({
            "type": "news", "source": "finnhub", "ticker": ticker,
            "title": article["title"], "sentiment": result["sentiment"],
            "summary": result.get("summary", ""), "url": article["url"],
            "date": article.get("datetime_str", ""),
        })
        new_urls.append(article["url"])

    if new_urls:
        insert_title_hashes(ticker, [a["title"] for a in new_articles if a["url"] in new_urls])
    return new_urls


def scan_news_yf(ticker: str, all_seen: set, client) -> list:
    """掃描 Yahoo Finance 新文章，分析後推 Telegram。回傳本次新增的 URL list。"""
    try:
        articles = fetch_yf_news(ticker)
    except RuntimeError as e:
        print(f"  [yf] {ticker} 跳過：{e}")
        return []
    except Exception as e:
        print(f"  [yf] {ticker} 抓取失敗：{e}")
        return []

    if not ticker_is_initialized(f"__yf_{ticker}__"):
        urls = [a["url"] for a in articles]
        insert_urls(f"__yf_{ticker}__", urls or [f"__yf_{ticker}__:initialized"])
        insert_title_hashes(f"__yf_{ticker}__", [a["title"] for a in articles])
        print(f"  [yf] {ticker} 初始化 {len(urls)} 篇（靜默，不發通知）")
        return []

    new_articles = [a for a in articles
                    if normalize_url(a["url"]) not in all_seen
                    and not title_is_seen(a["title"])]
    if not new_articles:
        return []

    print(f"  [yf] {ticker} 發現 {len(new_articles)} 篇新文章")
    new_urls = []

    for article in new_articles:
        try:
            result = tag_article(client, "groq", ticker, article)
            if article.get("content"):
                time.sleep(12)
        except Exception as e:
            print(f"    [yf] 分析失敗：{e}")
            new_urls.append(article["url"])
            continue

        msg = format_news_line(
            ticker=ticker,
            title=article["title"],
            sentiment=result["sentiment"],
            reason=result.get("summary", ""),
            url=article["url"],
            date=article.get("datetime_str", ""),
            confidence=result.get("confidence", 0.0),
            source="yahoo",
        )
        send_telegram(msg)
        log_daily({
            "type": "news", "source": "yahoo", "ticker": ticker,
            "title": article["title"], "sentiment": result["sentiment"],
            "summary": result.get("summary", ""), "url": article["url"],
            "date": article.get("datetime_str", ""),
        })
        new_urls.append(article["url"])

    if new_urls:
        insert_title_hashes(ticker, [a["title"] for a in new_articles if a["url"] in new_urls])
    return new_urls


def scan_filings(ticker: str, seen: dict) -> dict:
    """掃描 SEC 新財報，分析後推 Line。"""
    first_time = ticker not in seen
    cik = get_cik(ticker, verbose=first_time)
    if not cik:
        print(f"  [filings] 找不到 {ticker} CIK，跳過")
        return seen

    try:
        filings = get_rss_filings(cik, forms="8-K,10-Q,10-K")
    except Exception as e:
        print(f"  [filings] {ticker} RSS 失敗：{e}")
        return seen

    # Silent init: first time seeing this ticker, mark all current filings as seen
    if ticker not in seen:
        seen[ticker] = [f["accession"] for f in filings]
        print(f"  [filings] {ticker} 初始化 {len(seen[ticker])} 份財報（靜默，不發通知）")
        return seen

    # 安全檢查：若 RSS 的所有 accession 都不在 seen 裡，代表 CIK 或資料錯位
    # 直接靜默標為已讀，避免大量發送舊財報
    rss_acc = {f["accession"] for f in filings}
    overlap = rss_acc & set(seen[ticker])
    if filings and not overlap:
        print(f"  [filings] {ticker} 警告：seen 與 RSS 無交集，重置為靜默（可能 CIK 更換）")
        seen[ticker] = list(set(seen[ticker]) | rss_acc)
        return seen

    new_filings = [f for f in filings if f["accession"] not in seen[ticker]]

    if not new_filings:
        return seen

    # Only process the single most recent new filing to avoid flooding
    new_filings = new_filings[:1]
    print(f"  [filings] {ticker} 發現新財報：{new_filings[0]['form']} {new_filings[0]['date']}")

    for filing in new_filings:
        # 優先用 NotebookLM（直接吃 URL），失敗時 fallback Groq
        summary = None
        try:
            print(f"    [notebooklm] 分析中...")
            summary = analyze_filing_notebooklm(
                filing["index_url"], ticker, filing["form"], filing["date"]
            )
            print(f"    [notebooklm] 完成（{len(summary)} 字）")
        except Exception as e:
            print(f"    [notebooklm] 失敗（{e}），改用 Groq")
            text = fetch_filing_text(filing["index_url"])
            if not text:
                seen[ticker].append(filing["accession"])
                continue
            key = extract_key_sections(text) or text[:8000]
            try:
                summary = analyze_filing(ticker, filing["form"], filing["date"], key)
            except Exception as e2:
                print(f"    [groq] 財報分析失敗：{e2}")
                seen[ticker].append(filing["accession"])
                continue

        msg = format_filing_line(
            ticker=ticker,
            form=filing["form"],
            period=filing["date"],
            summary=summary,
        )
        send_telegram(msg)

        log_daily({
            "type": "filing", "ticker": ticker,
            "form": filing["form"], "date": filing["date"],
            "summary": summary,
        })

        seen[ticker].append(filing["accession"])

    seen[ticker] = seen[ticker][-50:]
    return seen


_cycle_counter = 0


def run_once():
    """執行一輪掃描。"""
    global _cycle_counter
    _cycle_counter += 1

    portfolio = json.loads(WATCHLIST.read_text()) if WATCHLIST.exists() else []
    # Only monitor tickers with track_news enabled
    tracked = [h for h in portfolio if h.get("track_news", True)]
    watchlist = [h["ticker"] for h in tracked]

    if not watchlist:
        print("  watchlist 空白或全部關閉追蹤，跳過")
        return

    init_db()
    all_seen = load_all_seen()
    seen_filings = load_json(SEEN_FILINGS)
    if not isinstance(seen_filings, dict):
        seen_filings = {}

    client = make_llm_client("groq")
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    print(f"\n[{now}] 掃描 {len(watchlist)} 支股票：{', '.join(watchlist)}")

    try:
        # ── Alpha Vantage：每 60 分鐘一次（全 ticker 單次 call）──────────────
        if _cycle_counter % AV_SCAN_EVERY == 1:
            print(f"  [av] 執行 AV 掃描（cycle {_cycle_counter}）...")
            av_new_urls = scan_news_av(watchlist, all_seen, client)
            if av_new_urls:
                insert_urls("__av__", av_new_urls)
                all_seen.update(av_new_urls)

        # ── Yahoo Finance：每 15 分鐘，每支 ticker 各自抓 ────────────────────
        if _cycle_counter % YF_SCAN_EVERY == 0:
            print(f"  [yf] 執行 Yahoo Finance 掃描（cycle {_cycle_counter}）...")
            for ticker in watchlist:
                yf_new_urls = scan_news_yf(ticker, all_seen, client)
                if yf_new_urls:
                    insert_urls(f"__yf_{ticker}__", yf_new_urls)
                    all_seen.update([normalize_url(u) for u in yf_new_urls])

        # ── Finnhub：每 30 分鐘，每支 ticker 各自抓 ─────────────────────────
        if _cycle_counter % FINNHUB_SCAN_EVERY == 0:
            print(f"  [finnhub] 執行 Finnhub 掃描（cycle {_cycle_counter}）...")
            for ticker in watchlist:
                fh_new_urls = scan_news_finnhub(ticker, all_seen, client)
                if fh_new_urls:
                    insert_urls(f"__fh_{ticker}__", fh_new_urls)
                    all_seen.update([normalize_url(u) for u in fh_new_urls])
                time.sleep(1)  # 1s between tickers，遠低於 60 calls/min 限制

        # ── Finviz：每 5 分鐘，每支 ticker 各自抓 ──────────────────────────
        for ticker in watchlist:
            new_urls = scan_news(ticker, all_seen, client)
            if new_urls:
                insert_urls(ticker, new_urls)
                all_seen.update(new_urls)
            seen_filings = scan_filings(ticker, seen_filings)
    finally:
        save_json(SEEN_FILINGS, seen_filings)

    # Daily cleanup at 3AM
    if datetime.datetime.now().hour == 3:
        deleted = cleanup_old_urls()
        if deleted:
            print(f"  [cleanup] 清除 {deleted} 筆 180 天前記錄")

    print("  完成")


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
