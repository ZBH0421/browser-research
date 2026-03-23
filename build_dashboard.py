"""
build_dashboard.py — 從 daily_log.json + portfolio.json 產生股票新聞儀表板 HTML
用法：python3 build_dashboard.py
輸出：output/dashboard.html
"""
import json
from pathlib import Path
from collections import defaultdict
from datetime import datetime, timedelta

BASE = Path(__file__).parent
PORTFOLIO_PATH = BASE / "../stockwatchlist/portfolio.json"
LOG_PATH = BASE / "daily_log.json"
OUT_PATH = BASE / "output/dashboard.html"

SECTOR_ORDER = [
    "Technology", "Communication Services", "Consumer Cyclical",
    "Financial Services", "Industrials", "Healthcare", "Basic Materials",
    "Digital Assets", "ETF", "Other",
]

SENTIMENT_META = {
    "bullish":  {"label": "看漲", "cls": "bull",    "dot": "#7da35f"},
    "bearish":  {"label": "看跌", "cls": "bear",    "dot": "#d94f4f"},
    "neutral":  {"label": "中立", "cls": "neutral", "dot": "#a8cde8"},
}

SOURCE_LABEL = {
    "finviz": "FINVIZ", "yahoo": "YAHOO",
    "alphavantage": "AV", "finnhub": "FINNHUB",
}

def load_portfolio():
    data = json.loads(PORTFOLIO_PATH.read_text())
    ticker_info = {}
    for h in data:
        sector = h.get("sector") or h.get("category") or "Other"
        if not sector:
            sector = "Other"
        ticker_info[h["ticker"]] = {
            "name": h["name"],
            "sector": sector,
            "track_news": h.get("track_news", False),
        }
    return ticker_info

def load_recent_news(days=3):
    log = json.loads(LOG_PATH.read_text())
    cutoff = (datetime.today() - timedelta(days=days)).date().isoformat()
    news_by_ticker = defaultdict(list)
    seen = set()
    for date_str in sorted(log.keys(), reverse=True):
        if date_str < cutoff:
            continue
        for entry in log[date_str]:
            if entry.get("type") != "news":
                continue
            key = (entry.get("ticker"), entry.get("url", entry.get("title", "")))
            if key in seen:
                continue
            seen.add(key)
            if len(news_by_ticker[entry["ticker"]]) >= 15:
                continue
            news_by_ticker[entry["ticker"]].append({
                "title": entry.get("title", ""),
                "summary": entry.get("summary", ""),
                "sentiment": entry.get("sentiment", "neutral"),
                "source": entry.get("source", ""),
                "date": entry.get("date", ""),
                "url": entry.get("url", "#"),
                "log_date": date_str,
            })
    return news_by_ticker

def group_by_sector(ticker_info, news_by_ticker):
    sectors = defaultdict(list)
    for ticker, info in ticker_info.items():
        if not info["track_news"]:
            continue
        items = news_by_ticker.get(ticker, [])
        if not items:
            continue
        sector = info["sector"]
        sectors[sector].append({
            "ticker": ticker,
            "name": info["name"],
            "news": items,
        })
    return sectors

def _extract_zh_title(summary: str, fallback: str) -> str:
    """從中文摘要擷取第一句作為標題；若無摘要則回傳英文原標題。"""
    if not summary or summary == "（文章內容無法取得，請點連結查看）":
        return fallback
    # 取第一個句號/換行前的內容，上限 60 字
    import re as _re
    first = _re.split(r"[。\n]", summary.strip())[0]
    return first[:60] + ("…" if len(first) > 60 else "")


def news_card_html(item, idx, ticker):
    s = item["sentiment"]
    meta = SENTIMENT_META.get(s, SENTIMENT_META["neutral"])
    src_label = SOURCE_LABEL.get(item["source"], item["source"].upper()) or "—"
    summary_escaped = item["summary"].replace("<", "&lt;").replace(">", "&gt;")
    en_title_escaped = item["title"].replace("<", "&lt;").replace(">", "&gt;")
    zh_title = _extract_zh_title(item["summary"], item["title"]).replace("<", "&lt;").replace(">", "&gt;")
    uid = f"{ticker}_{idx}"
    has_summary = bool(item["summary"].strip()) and item["summary"] != "（文章內容無法取得，請點連結查看）"
    no_content_tag = "" if has_summary else '<span class="tag tag-grey">無摘要</span>'

    return f"""
    <div class="news-card {meta['cls']}">
      <div class="news-main" onclick="toggleSummary('{uid}')" role="button" tabindex="0">
        <div class="news-left">
          <span class="dot" style="background:{meta['dot']}"></span>
          <div class="news-text">
            <a class="news-title" href="{item['url']}" target="_blank" onclick="event.stopPropagation()" title="{en_title_escaped}">{zh_title}</a>
            <div class="news-meta">
              <span class="tag tag-src">{src_label}</span>
              <span class="tag tag-sent {meta['cls']}">{meta['label']}</span>
              {no_content_tag}
              <span class="news-date">{item['date']}</span>
            </div>
          </div>
        </div>
        <button class="expand-btn" id="btn-{uid}" aria-label="展開摘要">{'▾' if has_summary else '·'}</button>
      </div>
      {'<div class="news-summary" id="sum-' + uid + '">' + summary_escaped + '</div>' if has_summary else ''}
    </div>"""

def sector_section_html(sector_name, stocks):
    tickers_html = ""
    for stock in stocks:
        ticker = stock["ticker"]
        name_short = stock["name"][:30] + ("…" if len(stock["name"]) > 30 else "")
        cards_html = "\n".join(
            news_card_html(item, i, ticker)
            for i, item in enumerate(stock["news"])
        )
        tickers_html += f"""
        <div class="stock-block">
          <div class="stock-header">
            <span class="stock-ticker">{ticker}</span>
            <span class="stock-name">{name_short}</span>
            <span class="stock-count">{len(stock['news'])} 則</span>
          </div>
          <div class="news-list">
            {cards_html}
          </div>
        </div>"""

    sector_id = sector_name.replace(" ", "_").lower()
    return f"""
    <section class="sector-section fade-up" id="sec-{sector_id}">
      <div class="sector-label">{sector_name}</div>
      <div class="stocks-grid">
        {tickers_html}
      </div>
    </section>"""

def build_html(sectors, ticker_info, generated_at):
    # Build tab list
    tab_sectors = [s for s in SECTOR_ORDER if s in sectors]
    tabs_html = "\n".join(
        f'<button class="tab-btn" data-sec="sec-{s.replace(" ", "_").lower()}" onclick="scrollToSec(this)">{s}</button>'
        for s in tab_sectors
    )

    # Build sections
    sections_html = ""
    for s in tab_sectors:
        sections_html += sector_section_html(s, sectors[s])

    # Stats
    total_news = sum(len(st["news"]) for stocks in sectors.values() for st in stocks)
    total_tickers = sum(len(stocks) for stocks in sectors.values())

    return f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Stock News Dashboard</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Syne:wght@400;600;700;800&family=Noto+Sans+TC:wght@400;500;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root {{
  --font-scale: 1;
  --black:     #111110;
  --cream:     #f4f2ec;
  --card-bg:   #ffffff;
  --border:    #e2dfd7;
  --grey-01:   #f0ede6;
  --grey-02:   #d4d0c8;
  --grey-03:   #8a8780;
  --grey-04:   #44433f;
  --accent:    #a8cde8;
  --accent-warm: #e8845a;
  --green:     #6fa050;
  --red:       #c94444;
  --blue:      #5a8fc4;
  --font:      'Syne', 'Noto Sans TC', sans-serif;
  --mono:      'JetBrains Mono', monospace;
  --radius:    12px;
  --radius-sm: 7px;
  --shadow:    0 2px 12px rgba(0,0,0,.07);
  --shadow-md: 0 4px 20px rgba(0,0,0,.12);
  --transition: .22s cubic-bezier(.4,0,.2,1);
}}

*, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
html {{ scroll-behavior: smooth; }}

body {{
  font-family: var(--font);
  background: var(--cream);
  color: var(--black);
  min-height: 100vh;
}}

/* ── HEADER ─────────────────────────────── */
.site-header {{
  background: var(--black);
  color: #fff;
  padding: 0 32px;
  position: sticky;
  top: 0;
  z-index: 100;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 58px;
  border-bottom: 1px solid #2a2a28;
}}
.site-logo {{
  font-size: 1.1rem;
  font-weight: 800;
  letter-spacing: -0.5px;
  color: #fff;
}}
.site-logo span {{ color: var(--accent); }}
.header-right {{
  display: flex;
  align-items: center;
  gap: 16px;
}}
.header-meta {{
  font-family: var(--mono);
  font-size: .72rem;
  color: var(--grey-03);
}}
.font-ctrl {{
  display: flex;
  gap: 2px;
}}
.font-ctrl button {{
  font-family: var(--mono);
  font-size: .72rem;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid #333;
  background: transparent;
  color: var(--grey-03);
  cursor: pointer;
  transition: var(--transition);
}}
.font-ctrl button:hover {{
  background: #222;
  color: #fff;
  border-color: var(--accent);
}}

/* ── HERO ────────────────────────────────── */
.hero {{
  background: var(--black);
  color: #fff;
  padding: 40px 32px 36px;
  border-bottom: 1px solid #1e1e1c;
}}
.hero-title {{
  font-size: clamp(2rem, 5vw, 3.2rem);
  font-weight: 800;
  letter-spacing: -2px;
  line-height: 1;
  margin-bottom: 10px;
}}
.hero-title span {{ color: var(--accent); }}
.hero-subtitle {{
  font-size: .9rem;
  color: var(--grey-03);
  font-family: var(--mono);
  margin-bottom: 28px;
}}
.hero-stats {{
  display: flex;
  gap: 32px;
}}
.stat-item {{
  display: flex;
  flex-direction: column;
  gap: 2px;
}}
.stat-num {{
  font-family: var(--mono);
  font-size: 1.6rem;
  font-weight: 500;
  color: #fff;
  line-height: 1;
}}
.stat-label {{
  font-size: .72rem;
  color: var(--grey-03);
  text-transform: uppercase;
  letter-spacing: 1px;
}}

/* ── TABS ────────────────────────────────── */
.tabs-bar {{
  background: var(--black);
  padding: 0 32px 16px;
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}}
.tab-btn {{
  font-family: var(--font);
  font-size: .78rem;
  font-weight: 600;
  padding: 6px 14px;
  border-radius: 100px;
  border: 1px solid #2e2e2c;
  background: transparent;
  color: var(--grey-03);
  cursor: pointer;
  transition: var(--transition);
  white-space: nowrap;
}}
.tab-btn:hover, .tab-btn.active {{
  background: var(--accent);
  color: var(--black);
  border-color: var(--accent);
}}

/* ── MAIN ────────────────────────────────── */
.main {{
  max-width: 1200px;
  margin: 0 auto;
  padding: 32px 24px 80px;
}}

/* ── SECTOR SECTION ──────────────────────── */
.sector-section {{
  margin-bottom: 48px;
}}
.sector-label {{
  font-size: .68rem;
  font-weight: 700;
  letter-spacing: 2px;
  text-transform: uppercase;
  color: var(--grey-03);
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 16px;
}}
.stocks-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 14px;
}}

/* ── STOCK BLOCK ─────────────────────────── */
.stock-block {{
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
  transition: box-shadow var(--transition);
}}
.stock-block:hover {{
  box-shadow: var(--shadow-md);
}}
.stock-header {{
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 16px 10px;
  border-bottom: 1px solid var(--grey-01);
  background: var(--grey-01);
}}
.stock-ticker {{
  font-family: var(--mono);
  font-size: .9rem;
  font-weight: 500;
  color: var(--black);
}}
.stock-name {{
  font-size: .75rem;
  color: var(--grey-03);
  flex: 1;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
.stock-count {{
  font-family: var(--mono);
  font-size: .68rem;
  color: var(--grey-02);
  background: var(--border);
  padding: 2px 7px;
  border-radius: 100px;
}}

/* ── NEWS LIST ───────────────────────────── */
.news-list {{
  padding: 6px 0;
}}
.news-card {{
  border-bottom: 1px solid var(--grey-01);
  transition: background var(--transition);
}}
.news-card:last-child {{ border-bottom: none; }}
.news-card:hover {{ background: #faf9f6; }}
.news-main {{
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  padding: 10px 14px 9px;
  cursor: pointer;
  gap: 8px;
}}
.news-left {{
  display: flex;
  align-items: flex-start;
  gap: 10px;
  flex: 1;
  min-width: 0;
}}
.dot {{
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
  margin-top: 5px;
}}
.news-text {{ flex: 1; min-width: 0; }}
.news-title {{
  display: block;
  font-size: .82rem;
  font-weight: 500;
  color: var(--black);
  line-height: 1.4;
  text-decoration: none;
  margin-bottom: 5px;
  word-break: break-word;
}}
.news-title:hover {{ color: var(--blue); text-decoration: underline; }}
.news-meta {{
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}}
.tag {{
  font-family: var(--mono);
  font-size: .62rem;
  padding: 1px 6px;
  border-radius: var(--radius-sm);
  font-weight: 500;
}}
.tag-src  {{ background: #edf0f5; color: var(--grey-04); }}
.tag-grey {{ background: var(--grey-01); color: var(--grey-03); }}
.tag-sent.bull    {{ background: #edf5ea; color: var(--green); }}
.tag-sent.bear    {{ background: #faeaea; color: var(--red); }}
.tag-sent.neutral {{ background: #eaf1f8; color: var(--blue); }}
.news-date {{
  font-family: var(--mono);
  font-size: .62rem;
  color: var(--grey-02);
}}
.expand-btn {{
  background: none;
  border: none;
  font-size: .9rem;
  color: var(--grey-02);
  cursor: pointer;
  flex-shrink: 0;
  padding: 0 2px;
  transition: color var(--transition), transform var(--transition);
  line-height: 1;
  margin-top: 2px;
}}
.expand-btn.open {{
  color: var(--accent);
  transform: rotate(180deg);
}}

/* ── SUMMARY ─────────────────────────────── */
.news-summary {{
  display: none;
  padding: 10px 14px 12px 31px;
  font-size: .8rem;
  line-height: 1.75;
  color: var(--grey-04);
  border-top: 1px dashed var(--grey-01);
  background: #fafaf8;
  white-space: pre-wrap;
  word-break: break-word;
}}
.news-summary.open {{ display: block; animation: slideDown .2s ease; }}

@keyframes slideDown {{
  from {{ opacity: 0; transform: translateY(-4px); }}
  to   {{ opacity: 1; transform: translateY(0); }}
}}

/* ── FADE-UP ─────────────────────────────── */
.fade-up {{
  opacity: 0;
  transform: translateY(16px);
  transition: opacity .5s ease, transform .5s ease;
}}
.fade-up.visible {{
  opacity: 1;
  transform: translateY(0);
}}

/* ── FOOTER ──────────────────────────────── */
.site-footer {{
  text-align: center;
  padding: 24px;
  font-size: .72rem;
  color: var(--grey-02);
  font-family: var(--mono);
  border-top: 1px solid var(--border);
}}

@media (max-width: 640px) {{
  .hero {{ padding: 28px 16px 24px; }}
  .tabs-bar {{ padding: 0 16px 12px; }}
  .main {{ padding: 20px 12px 60px; }}
  .stocks-grid {{ grid-template-columns: 1fr; }}
  .hero-stats {{ gap: 20px; }}
}}
</style>
</head>
<body>

<header class="site-header">
  <div class="site-logo">Stock<span>·</span>Watch</div>
  <div class="header-right">
    <div class="font-ctrl" title="字體大小">
      <button onclick="adjustFont(-1)" aria-label="縮小字體">A−</button>
      <button onclick="adjustFont(0)"  aria-label="重置字體">A</button>
      <button onclick="adjustFont(1)"  aria-label="放大字體">A+</button>
    </div>
    <div class="header-meta">產生時間：{generated_at}</div>
  </div>
</header>

<div class="hero">
  <div class="hero-title">Portfolio<br><span>News</span></div>
  <div class="hero-subtitle">近 3 日新聞摘要 · 點擊展開中文分析</div>
  <div class="hero-stats">
    <div class="stat-item">
      <span class="stat-num">{total_tickers}</span>
      <span class="stat-label">追蹤標的</span>
    </div>
    <div class="stat-item">
      <span class="stat-num">{total_news}</span>
      <span class="stat-label">則新聞</span>
    </div>
    <div class="stat-item">
      <span class="stat-num">{len(sectors)}</span>
      <span class="stat-label">個產業</span>
    </div>
  </div>
</div>

<div class="tabs-bar">
  {tabs_html}
</div>

<main class="main">
  {sections_html}
</main>

<footer class="site-footer">
  自動產生 · 資料來源：Finviz / Yahoo Finance / Alpha Vantage / Finnhub · 僅供參考，非投資建議
</footer>

<script>
// 字體大小控制（步進 10%，範圍 70%–150%，記住偏好）
(function() {{
  const saved = parseFloat(localStorage.getItem('fontScale') || '1');
  document.documentElement.style.setProperty('--font-scale', saved);
  document.documentElement.style.fontSize = (saved * 100) + '%';
}})();

function adjustFont(dir) {{
  const current = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;
  let next = dir === 0 ? 1 : Math.round((current + dir * 0.1) * 10) / 10;
  next = Math.min(1.5, Math.max(0.7, next));
  document.documentElement.style.fontSize = (next * 100) + '%';
  localStorage.setItem('fontScale', next);
}}

function toggleSummary(uid) {{
  const sum = document.getElementById('sum-' + uid);
  const btn = document.getElementById('btn-' + uid);
  if (!sum) return;
  const isOpen = sum.classList.contains('open');
  sum.classList.toggle('open', !isOpen);
  if (btn) btn.classList.toggle('open', !isOpen);
}}

function scrollToSec(btn) {{
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  const sec = document.getElementById(btn.dataset.sec);
  if (sec) sec.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
}}

// Fade-up on scroll
const observer = new IntersectionObserver((entries) => {{
  entries.forEach(e => {{ if (e.isIntersecting) e.target.classList.add('visible'); }});
}}, {{ threshold: 0.05 }});
document.querySelectorAll('.fade-up').forEach(el => observer.observe(el));
</script>
</body>
</html>"""

def main():
    ticker_info = load_portfolio()
    news_by_ticker = load_recent_news(days=3)
    sectors_raw = group_by_sector(ticker_info, news_by_ticker)

    # Sort sectors by predefined order
    sectors = {}
    for s in SECTOR_ORDER:
        if s in sectors_raw:
            sectors[s] = sorted(sectors_raw[s], key=lambda x: -len(x["news"]))
    for s in sectors_raw:
        if s not in sectors:
            sectors[s] = sectors_raw[s]

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    html = build_html(sectors, ticker_info, generated_at)
    OUT_PATH.write_text(html, encoding="utf-8")
    print(f"✅ 產生完成：{OUT_PATH}")
    print(f"   {sum(len(st['news']) for stocks in sectors.values() for st in stocks)} 則新聞 / {sum(len(s) for s in sectors.values())} 支股票 / {len(sectors)} 個產業")

if __name__ == "__main__":
    main()
