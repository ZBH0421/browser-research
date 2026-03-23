# Stock Monitor System — Design Doc
Date: 2026-03-07

## Overview

自動化股票監控系統，24/7 追蹤 watchlist 股票的新聞與 SEC 財報，
透過 Line 即時通知、每日 Email 彙整報告。

---

## Goals

- Finviz 新聞：發現新文章 → Groq 分析 → 立刻推 Line
- SEC EDGAR：發現新 8-K / 10-Q → Groq 分析 → 立刻推 Line
- 每天台灣時間 08:00 → 前一日所有消息彙整 → 寄 Email
- 部署在 Google Cloud 免費 VM（e2-micro），永久免費運行

---

## Architecture

```
watchlist.json
      ↓
monitor.py（每 5 分鐘）
  ├── scrape_news.py    → Finviz 新文章 → Groq 分析 → Line 通知
  └── fetch_filings.py → SEC RSS 新財報 → Groq 分析 → Line 通知

cron（每天 00:00 UTC = 08:00 台灣）
  └── daily_digest.py  → 整理昨日紀錄 → Email 報告
```

---

## Components

### 1. watchlist.json
```json
{
  "tickers": ["ONDS", "AAPL", "NVDA"]
}
```

### 2. monitor.py（主監控）
- 每 5 分鐘執行
- 讀取 watchlist.json
- 對每個 ticker：
  - 呼叫 Finviz 掃描，比對 seen_urls.json，找出新文章
  - 呼叫 SEC RSS 掃描，比對 seen_filings.json，找出新財報
- 有新內容 → Groq 分析 → notify.py 推 Line
- 把新內容寫進 daily_log.json 供晚間 digest 使用

### 3. fetch_filings.py（SEC EDGAR）
- 輸入：ticker
- 流程：
  1. ticker → CIK（透過 EDGAR company search）
  2. 訂閱該公司 RSS feed：`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=8-K,10-Q&dateb=&owner=include&count=10&output=atom`
  3. 發現新 filing → 抓 HTM 全文
  4. 解析關鍵段落：財務數字摘要（~2K tokens）+ MD&A（~8K tokens）+ Guidance（~1K tokens）
  5. 總計 ~11K tokens，送 Groq qwen3-32b 分析

### 4. notify.py（通知）
- **Line Notify**：每篇新聞 / 每份財報立刻推送
- **Email（Gmail SMTP）**：daily_digest.py 每天 08:00 台灣時間觸發

### 5. daily_digest.py（每日彙整）
- 讀取 daily_log.json（當日所有新聞 + 財報）
- 用 Groq 生成每個 ticker 的每日總結
- 寄送 HTML Email

---

## State Files

| 檔案 | 用途 |
|---|---|
| `watchlist.json` | 追蹤股票清單 |
| `seen_urls.json` | 已處理新聞 URL（避免重複） |
| `seen_filings.json` | 已處理財報 accession number |
| `daily_log.json` | 當日累積紀錄，供 digest 使用 |

---

## Notification Format

### Line（即時）
```
[新聞] ONDS
標題：Ondas Receives $20M Order...
情緒：BULLISH
原因：公司獲得新訂單顯示需求強勁
時間：2026-03-07 10:30
```

```
[財報] ONDS 10-Q
期間：2025 Q3（截至 2025-09-30）
營收：$12.3M  EPS：-$0.08
重點：公司上調全年展望，OAS 部門營收成長 45%
```

### Email（每日 08:00）
- 主旨：`[股票監控] 2026-03-07 每日報告`
- 內容：各 ticker 昨日新聞數量、情緒分佈、重要財報、整體總結

---

## Token Budget（Groq qwen3-32b 免費層）

| 項目 | 每次 tokens | 每日估計 |
|---|---|---|
| 新聞分析 | ~400 tokens/篇 | ~200 篇 = 80K |
| 財報分析 | ~13K tokens/份 | ~3 份 = 39K |
| 每日 digest | ~5K tokens | 5K |
| **合計** | | **~124K / 500K** |

免費額度（500K TPD）充裕，有約 4 倍餘裕。

---

## Deployment（Google Cloud e2-micro）

```bash
# 主監控（持續輪詢）
python3 monitor.py &

# 每日 digest（crontab，00:00 UTC = 08:00 台灣）
0 0 * * * cd /home/user/browser_research && python3 daily_digest.py
```

所需環境變數（.env）：
- `GROQ_API_KEY`
- `LINE_NOTIFY_TOKEN`
- `GMAIL_USER` / `GMAIL_APP_PASSWORD`
- `NOTIFY_EMAIL`（收件人）

---

## Out of Scope（本次不做）

- Web UI 管理 watchlist
- Reddit / StockTwits 社群情緒
- 付費新聞來源（Barron's、Bloomberg）
- 技術指標分析
