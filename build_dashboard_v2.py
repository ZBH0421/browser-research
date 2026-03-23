"""
build_dashboard_v2.py — Plan A design (Dark Editorial, shadcn zinc)
同樣讀取 daily_log.json + portfolio.json，輸出 output/dashboard_v2.html
原本的 build_dashboard.py / dashboard.html 完全不受影響。

用法：python3 build_dashboard_v2.py
"""
import json
import re
from pathlib import Path
from collections import defaultdict
from datetime import datetime, timedelta

BASE = Path(__file__).parent
PORTFOLIO_PATH = BASE / "../stockwatchlist/portfolio.json"
LOG_PATH       = BASE / "daily_log.json"
OUT_PATH       = BASE / "output/dashboard_v2.html"
OUT_PATH.parent.mkdir(exist_ok=True)

SECTOR_ORDER = [
    "Technology", "Communication Services", "Consumer Cyclical",
    "Financial Services", "Industrials", "Healthcare", "Basic Materials",
    "Digital Assets", "ETF", "Other",
]

SENTIMENT = {
    "bullish": ("bull",    "看漲", "#f59e0b", "#78350f"),
    "bearish": ("bear",    "看跌", "#f43f5e", "#881337"),
    "neutral": ("neutral", "中立", "#52525b", "#27272a"),
}

# ── DATA LOADING ──────────────────────────────────────────────────

def load_portfolio():
    data = json.loads(PORTFOLIO_PATH.read_text())
    out = {}
    for h in data:
        out[h["ticker"]] = {
            "name":       h["name"],
            "sector":     h.get("sector") or h.get("category") or "Other",
            "track_news": h.get("track_news", False),
        }
    return out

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
                "title":     entry.get("title", ""),
                "summary":   entry.get("summary", ""),
                "sentiment": entry.get("sentiment", "neutral"),
                "source":    entry.get("source", ""),
                "date":      entry.get("date", ""),
                "url":       entry.get("url", "#"),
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
        sectors[info["sector"]].append({
            "ticker": ticker,
            "name":   info["name"],
            "news":   items,
        })
    return sectors

# ── HELPERS ───────────────────────────────────────────────────────

def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

def zh_title(summary, fallback):
    if not summary or summary == "（文章內容無法取得，請點連結查看）":
        return esc(fallback)
    first = re.split(r"[。\n]", summary.strip())[0]
    t = first[:60] + ("…" if len(first) > 60 else "")
    return esc(t)

# ── HTML BUILDERS ─────────────────────────────────────────────────

def card_html(item, idx, ticker):
    s = item["sentiment"]
    cls, label, color, bg = SENTIMENT.get(s, SENTIMENT["neutral"])
    uid     = f"{ticker}_{idx}"
    zh      = zh_title(item["summary"], item["title"])
    en      = esc(item["title"])
    summ    = esc(item["summary"])
    source  = esc((item["source"] or "").upper()) or "—"
    date    = esc(item["date"])
    url     = esc(item["url"] if item["url"] and item["url"].startswith("http") else "#")
    has_sum = bool(item["summary"].strip()) and item["summary"] != "（文章內容無法取得，請點連結查看）"
    expand_btn  = (f"<button class='nc-expand' onclick='toggleSum(\"{uid}\")'>"
                   f"摘要 <span id='arr-{uid}'>↓</span></button>") if has_sum else ""
    summary_div = f"<div class='nc-sum' id='sum-{uid}'>{summ}</div>" if has_sum else ""

    return f"""
    <div class="nc {cls}">
      <div class="nc-top">
        <div class="nc-meta">
          <span class="nc-src">{source}</span>
          <span class="nc-sent {cls}">{label}</span>
          <span class="nc-date">{date}</span>
        </div>
        <a class="nc-zh" href="{url}" target="_blank" title="{en}">{zh}</a>
        <p class="nc-en">{en}</p>
      </div>
      <div class="nc-foot">
        {expand_btn}
      </div>
      {summary_div}
    </div>"""

def sector_html(sector_name, stocks):
    blocks = ""
    for stock in stocks:
        cards = "".join(card_html(item, i, stock["ticker"]) for i, item in enumerate(stock["news"]))
        ticker = esc(stock["ticker"])
        name   = esc(stock["name"][:28] + ("…" if len(stock["name"]) > 28 else ""))
        count  = len(stock["news"])
        blocks += f"""
      <div class="sb">
        <div class="sb-head">
          <span class="sb-ticker">{ticker}</span>
          <span class="sb-name">{name}</span>
          <span class="sb-count">{count}</span>
        </div>
        <div class="sb-cards">{cards}</div>
      </div>"""

    sec_id = re.sub(r"\W", "_", sector_name).lower()
    return f"""
  <section class="sec" id="sec-{sec_id}" data-sector="{esc(sector_name)}">
    <div class="sec-head">
      <span class="sec-name">{esc(sector_name)}</span>
      <div class="sec-line"></div>
      <span class="sec-cnt">{sum(len(s['news']) for s in stocks)} 則</span>
    </div>
    <div class="sec-grid">{blocks}</div>
  </section>"""

# ── MAIN TEMPLATE ─────────────────────────────────────────────────

def build_html(sectors_map, ticker_info, generated_at):
    # ordered sectors
    ordered = [s for s in SECTOR_ORDER if s in sectors_map] + \
              [s for s in sectors_map if s not in SECTOR_ORDER]

    # watchlist sidebar (track_news tickers only)
    watch_tickers = [
        (t, info) for t, info in ticker_info.items() if info["track_news"]
    ]
    watch_html = "".join(f"""
      <div class="wt-item" onclick="scrollSec('{re.sub(r'[^A-Za-z0-9]','_',info['sector']).lower()}')">
        <div class="wt-left">
          <span class="wt-sym">{esc(t)}</span>
          <span class="wt-name">{esc(info['name'][:18])}</span>
        </div>
        <span class="wt-sec">{esc(info['sector'][:12])}</span>
      </div>""" for t, info in watch_tickers)

    # sector pills
    pills = "".join(
        f'<button class="pill" data-sec="sec-{re.sub(r"[^A-Za-z0-9]","_",s).lower()}" '
        f'onclick="scrollSec(\'{re.sub(r"[^A-Za-z0-9]","_",s).lower()}\')">{esc(s)}</button>'
        for s in ordered
    )

    # all sections
    sections = "".join(sector_html(s, sectors_map[s]) for s in ordered)

    # stats
    total_news    = sum(len(st["news"]) for stocks in sectors_map.values() for st in stocks)
    total_tickers = sum(len(s) for s in sectors_map.values())
    bull_count    = sum(
        1 for stocks in sectors_map.values()
        for st in stocks for item in st["news"]
        if item["sentiment"] == "bullish"
    )
    bear_count    = sum(
        1 for stocks in sectors_map.values()
        for st in stocks for item in st["news"]
        if item["sentiment"] == "bearish"
    )

    # ticker strip (just symbols)
    sym_list = " &nbsp;·&nbsp; ".join(t for t, _ in watch_tickers)

    return f"""<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>StockWatch v2</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,400;0,600;0,700;1,400&family=DM+Mono:wght@300;400;500&family=Noto+Sans+TC:wght@300;400;500&display=swap" rel="stylesheet">
<style>
:root {{
  --bg:      #09090b;
  --sf:      #18181b;
  --sf2:     #1f1f23;
  --bd:      #27272a;
  --bd2:     #3f3f46;
  --tx:      #fafafa;
  --mu:      #a1a1aa;
  --fa:      #52525b;
  --am:      #f59e0b;
  --am2:     #78350f;
  --ro:      #f43f5e;
  --ro2:     #881337;
  --sky:     #38bdf8;
  --gn:      #4ade80;
  --fs:      14px;
}}
*,*::before,*::after{{box-sizing:border-box;margin:0;padding:0}}
html{{font-size:var(--fs)}}
body{{background:var(--bg);color:var(--tx);font-family:'Noto Sans TC',sans-serif;font-weight:300;min-height:100vh;overflow-x:hidden}}

/* TICKER STRIP */
.tstrip{{background:var(--sf);border-bottom:1px solid var(--bd);height:34px;overflow:hidden;position:sticky;top:0;z-index:200}}
.ttrack{{display:flex;align-items:center;height:100%;white-space:nowrap;animation:scrollL 60s linear infinite}}
.ttrack:hover{{animation-play-state:paused}}
@keyframes scrollL{{0%{{transform:translateX(0)}}100%{{transform:translateX(-50%)}}}}
.ttrack span{{font-family:'DM Mono',monospace;font-size:11px;color:var(--fa);padding:0 20px;border-right:1px solid var(--bd)}}

/* LAYOUT */
.shell{{display:grid;grid-template-columns:220px 1fr;min-height:calc(100vh - 34px)}}

/* SIDEBAR */
.sidebar{{background:var(--sf);border-right:1px solid var(--bd);padding:20px 0;position:sticky;top:34px;height:calc(100vh - 34px);overflow-y:auto;display:flex;flex-direction:column}}
.sb-logo{{padding:0 18px 20px;border-bottom:1px solid var(--bd);margin-bottom:8px}}
.sb-logo-main{{font-family:'Playfair Display',serif;font-size:19px;font-weight:700;letter-spacing:-0.02em}}
.sb-logo-sub{{font-family:'DM Mono',monospace;font-size:9px;color:var(--fa);letter-spacing:0.14em;text-transform:uppercase;margin-top:3px}}
.sb-sec{{padding:14px 18px 8px}}
.sb-label{{font-family:'DM Mono',monospace;font-size:9px;letter-spacing:0.14em;text-transform:uppercase;color:var(--fa);margin-bottom:8px}}

/* Watchlist */
.wt-item{{display:flex;align-items:center;justify-content:space-between;padding:7px 8px;border-radius:5px;cursor:pointer;margin-bottom:1px;transition:background .15s}}
.wt-item:hover{{background:var(--sf2)}}
.wt-left{{display:flex;flex-direction:column;gap:1px}}
.wt-sym{{font-family:'DM Mono',monospace;font-size:12px;font-weight:500;color:var(--sky);letter-spacing:0.04em}}
.wt-name{{font-size:10px;color:var(--fa)}}
.wt-sec{{font-size:9px;color:var(--fa);max-width:80px;text-align:right;line-height:1.3}}

/* Sentiment bar */
.sent-bar-wrap{{padding:0 18px 12px}}
.sent-bar-track{{display:flex;gap:3px;height:5px;border-radius:3px;overflow:hidden;margin-bottom:6px}}
.sent-bar-bull{{background:var(--am);border-radius:3px 0 0 3px}}
.sent-bar-neut{{background:var(--fa)}}
.sent-bar-bear{{background:var(--ro);border-radius:0 3px 3px 0}}
.sent-nums{{display:flex;justify-content:space-between;font-family:'DM Mono',monospace;font-size:10px}}
.sn-bull{{color:var(--am)}}.sn-neut{{color:var(--fa)}}.sn-bear{{color:var(--ro)}}

/* Font control */
.font-ctrl{{padding:14px 18px;margin-top:auto;border-top:1px solid var(--bd)}}
.font-btns{{display:flex;gap:3px;margin-top:6px}}
.font-btn{{flex:1;background:var(--sf2);border:1px solid var(--bd);color:var(--mu);border-radius:4px;padding:5px 0;font-family:'DM Mono',monospace;font-size:11px;cursor:pointer;transition:all .15s;text-align:center}}
.font-btn:hover{{border-color:var(--bd2);color:var(--tx)}}
.font-btn.on{{background:var(--am2);border-color:var(--am);color:var(--am)}}

/* MAIN */
.main-hd{{padding:18px 26px 0;border-bottom:1px solid var(--bd);display:flex;flex-direction:column;gap:14px}}
.hd-row{{display:flex;align-items:center;justify-content:space-between}}
.page-title{{font-family:'Playfair Display',serif;font-size:21px;font-weight:600;letter-spacing:-0.02em}}
.page-date{{font-family:'DM Mono',monospace;font-size:11px;color:var(--fa)}}
.stats-row{{display:flex;gap:22px;padding-bottom:14px}}
.st-item{{display:flex;align-items:baseline;gap:5px}}
.st-num{{font-family:'DM Mono',monospace;font-size:20px;font-weight:500}}
.st-lbl{{font-size:11px;color:var(--fa)}}
.st-div{{width:1px;background:var(--bd)}}

/* Sector pills */
.pills-row{{padding:14px 26px;border-bottom:1px solid var(--bd);display:flex;gap:5px;flex-wrap:wrap}}
.pill{{flex-shrink:0;padding:4px 13px;border-radius:20px;border:1px solid var(--bd);background:transparent;color:var(--mu);font-size:11px;font-family:'DM Mono',monospace;cursor:pointer;transition:all .15s;letter-spacing:0.02em}}
.pill:hover{{border-color:var(--bd2);color:var(--tx)}}
.pill.on{{background:var(--am);border-color:var(--am);color:#000;font-weight:500}}

/* News feed */
.feed{{padding:18px 26px 60px}}

/* Sector */
.sec{{margin-bottom:32px}}
.sec-head{{display:flex;align-items:center;gap:10px;padding:6px 0 14px;margin-top:6px}}
.sec-name{{font-family:'Playfair Display',serif;font-size:15px;font-style:italic;color:var(--mu);font-weight:400}}
.sec-line{{flex:1;height:1px;background:var(--bd)}}
.sec-cnt{{font-family:'DM Mono',monospace;font-size:10px;color:var(--fa)}}
.sec-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:10px}}

/* Stock block */
.sb{{background:var(--sf);border:1px solid var(--bd);border-radius:7px;overflow:hidden}}
.sb-head{{display:flex;align-items:center;gap:7px;padding:10px 14px 8px;background:var(--sf2);border-bottom:1px solid var(--bd)}}
.sb-ticker{{font-family:'DM Mono',monospace;font-size:12px;font-weight:500;color:var(--sky);letter-spacing:0.05em}}
.sb-name{{font-size:11px;color:var(--fa);flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.sb-count{{font-family:'DM Mono',monospace;font-size:10px;color:var(--fa);background:var(--bd);padding:1px 6px;border-radius:20px}}
.sb-cards{{padding:4px 0}}

/* News card */
.nc{{border-bottom:1px solid var(--bd);position:relative;transition:background .15s}}
.nc:last-child{{border-bottom:none}}
.nc:hover{{background:var(--sf2)}}
.nc::before{{content:'';position:absolute;left:0;top:0;bottom:0;width:2px}}
.nc.bull::before{{background:var(--am)}}
.nc.bear::before{{background:var(--ro)}}
.nc.neutral::before{{background:var(--fa)}}
.nc-top{{padding:10px 14px 8px 16px}}
.nc-meta{{display:flex;align-items:center;gap:5px;margin-bottom:6px}}
.nc-src{{font-family:'DM Mono',monospace;font-size:9px;background:var(--sf2);border:1px solid var(--bd2);color:var(--mu);padding:1px 5px;border-radius:3px}}
.nc-sent{{font-family:'DM Mono',monospace;font-size:9px;padding:1px 5px;border-radius:3px;font-weight:500}}
.nc-sent.bull{{background:var(--am2);color:var(--am)}}
.nc-sent.bear{{background:var(--ro2);color:var(--ro)}}
.nc-sent.neutral{{background:var(--sf2);color:var(--fa)}}
.nc-date{{font-family:'DM Mono',monospace;font-size:9px;color:var(--fa);margin-left:auto}}
.nc-zh{{font-family:'Playfair Display',serif;font-size:13.5px;font-weight:600;line-height:1.45;color:var(--tx);letter-spacing:-0.01em;display:block;text-decoration:none;margin-bottom:4px}}
.nc-zh:hover{{color:var(--am)}}
.nc-en{{font-size:11px;color:var(--mu);line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}}
.nc-foot{{padding:6px 14px 8px 16px;display:flex;justify-content:flex-end;border-top:1px solid var(--bd)}}
.nc-expand{{background:none;border:none;color:var(--fa);font-size:10px;font-family:'DM Mono',monospace;cursor:pointer;display:flex;align-items:center;gap:3px;transition:color .15s;letter-spacing:0.04em}}
.nc-expand:hover{{color:var(--mu)}}
.nc-sum{{display:none;padding:10px 14px 12px 16px;font-size:11.5px;line-height:1.75;color:var(--mu);background:var(--sf2);border-top:1px solid var(--bd);white-space:pre-wrap;word-break:break-word}}
.nc-sum.open{{display:block}}

/* scrollbar */
::-webkit-scrollbar{{width:4px}}
::-webkit-scrollbar-track{{background:var(--bg)}}
::-webkit-scrollbar-thumb{{background:var(--bd2);border-radius:2px}}
</style>
</head>
<body>

<div class="tstrip">
  <div class="ttrack">
    <span>{sym_list}</span>
    <span aria-hidden="true">{sym_list}</span>
  </div>
</div>

<div class="shell">

  <aside class="sidebar">
    <div class="sb-logo">
      <div class="sb-logo-main">StockWatch</div>
      <div class="sb-logo-sub">市場動態監控</div>
    </div>

    <div class="sb-sec">
      <div class="sb-label">持股觀察</div>
      {watch_html}
    </div>

    <div style="height:1px;background:var(--bd);margin:4px 18px 12px"></div>

    <div class="sb-sec">
      <div class="sb-label">情緒分布</div>
    </div>
    <div class="sent-bar-wrap">
      <div class="sent-bar-track">
        <div class="sent-bar-bull" style="flex:{bull_count}"></div>
        <div class="sent-bar-neut" style="flex:{total_news - bull_count - bear_count}"></div>
        <div class="sent-bar-bear" style="flex:{bear_count}"></div>
      </div>
      <div class="sent-nums">
        <span class="sn-bull">▲ {bull_count}</span>
        <span class="sn-neut">— {total_news - bull_count - bear_count}</span>
        <span class="sn-bear">▼ {bear_count}</span>
      </div>
    </div>

    <div class="font-ctrl">
      <div class="sb-label">字體大小</div>
      <div class="font-btns">
        <button class="font-btn" id="fs-sm" onclick="setFs(12)">A−</button>
        <button class="font-btn on"  id="fs-md" onclick="setFs(14)">A</button>
        <button class="font-btn" id="fs-lg" onclick="setFs(16)">A+</button>
      </div>
    </div>
  </aside>

  <main>
    <div class="main-hd">
      <div class="hd-row">
        <div class="page-title">市場動態</div>
        <div class="page-date">產生：{generated_at}</div>
      </div>
      <div class="stats-row">
        <div class="st-item"><span class="st-num">{total_news}</span><span class="st-lbl">則新聞</span></div>
        <div class="st-div"></div>
        <div class="st-item"><span class="st-num">{total_tickers}</span><span class="st-lbl">支股票</span></div>
        <div class="st-div"></div>
        <div class="st-item"><span class="st-num" style="color:var(--am)">{bull_count}</span><span class="st-lbl" style="color:var(--am)">看漲</span></div>
        <div class="st-div"></div>
        <div class="st-item"><span class="st-num" style="color:var(--ro)">{bear_count}</span><span class="st-lbl" style="color:var(--ro)">看跌</span></div>
      </div>
    </div>

    <div class="pills-row" id="pillsRow">
      {pills}
    </div>

    <div class="feed" id="feed">
      {sections}
    </div>
  </main>
</div>

<script>
// Font size
const FSMap = {{'sm':12,'md':14,'lg':16}};
function setFs(sz) {{
  document.documentElement.style.setProperty('--fs', sz+'px');
  localStorage.setItem('v2-fs', sz);
  ['sm','md','lg'].forEach(k => document.getElementById('fs-'+k).classList.remove('on'));
  if (sz<=12) document.getElementById('fs-sm').classList.add('on');
  else if (sz>=16) document.getElementById('fs-lg').classList.add('on');
  else document.getElementById('fs-md').classList.add('on');
}}
(function(){{
  const s = localStorage.getItem('v2-fs');
  if (s) setFs(parseInt(s));
}})();

// Summary toggle
function toggleSum(uid) {{
  const el = document.getElementById('sum-'+uid);
  const arr = document.getElementById('arr-'+uid);
  if (!el) return;
  el.classList.toggle('open');
  if (arr) arr.textContent = el.classList.contains('open') ? '↑' : '↓';
}}

// Sector scroll
function scrollSec(secId) {{
  const el = document.getElementById('sec-'+secId);
  if (el) el.scrollIntoView({{behavior:'smooth', block:'start'}});
  document.querySelectorAll('.pill').forEach(p => p.classList.remove('on'));
  const pill = document.querySelector('.pill[data-sec="sec-'+secId+'"]');
  if (pill) pill.classList.add('on');
}}

// Highlight pill on scroll
const secs = document.querySelectorAll('.sec');
const obs = new IntersectionObserver(entries => {{
  entries.forEach(e => {{
    if (e.isIntersecting) {{
      const id = e.target.id;
      document.querySelectorAll('.pill').forEach(p => p.classList.toggle('on', p.dataset.sec === id));
    }}
  }});
}}, {{threshold: 0.25}});
secs.forEach(s => obs.observe(s));
</script>
</body>
</html>"""

# ── ENTRY POINT ───────────────────────────────────────────────────

def main():
    ticker_info   = load_portfolio()
    news_by_ticker = load_recent_news(days=3)
    sectors_raw   = group_by_sector(ticker_info, news_by_ticker)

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
    total_news    = sum(len(st["news"]) for stocks in sectors.values() for st in stocks)
    total_tickers = sum(len(s) for s in sectors.values())
    print(f"✅ {OUT_PATH}")
    print(f"   {total_news} 則新聞 / {total_tickers} 支股票 / {len(sectors)} 個產業")

if __name__ == "__main__":
    main()
