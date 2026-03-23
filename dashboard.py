"""
dashboard.py — Web dashboard to view analyze_news.py results + watchlist management.

Usage:
    python dashboard.py
    → open http://localhost:5100
"""
import re
import json
import os
import datetime
import functools
from pathlib import Path
from flask import Flask, render_template_string, request, Response, redirect, url_for
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
OUTPUT_DIR = Path(__file__).parent / "output"
PORTFOLIO_PATH = Path(__file__).parent.parent / "stock_watchlist" / "portfolio.json"


# ── auth ──────────────────────────────────────────────────────────────────────

def _check_auth(username, password):
    return (username == os.getenv("DASHBOARD_USER", "admin") and
            password == os.getenv("DASHBOARD_PASS", ""))

def requires_auth(f):
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or not _check_auth(auth.username, auth.password):
            return Response("請登入", 401,
                            {"WWW-Authenticate": 'Basic realm="Stock Monitor"'})
        return f(*args, **kwargs)
    return decorated

# ── parser ────────────────────────────────────────────────────────────────────

def list_analysis_files():
    """Return sorted list of analysis TXT files (newest first)."""
    files = sorted(
        OUTPUT_DIR.glob("*_analysis.txt"),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    return files


def parse_analysis(path: Path) -> dict:
    """Parse an analysis TXT into a structured dict."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    result = {
        "ticker": "",
        "date": "",
        "provider": "",
        "summary": "",
        "bullish": 0,
        "bearish": 0,
        "neutral": 0,
        "articles": [],
        "filename": path.name,
    }

    # Header line: TICKER: ONDS  |  2026-03-07  |  provider: groq
    for line in lines[:5]:
        m = re.search(r"TICKER:\s*(\w+)\s*\|\s*([\d-]+)\s*\|\s*provider:\s*(\w+)", line)
        if m:
            result["ticker"] = m.group(1)
            result["date"] = m.group(2)
            result["provider"] = m.group(3)
            break

    # Overall summary block
    in_summary = False
    summary_lines = []
    for line in lines:
        if line.strip() == "OVERALL SUMMARY":
            in_summary = True
            continue
        if in_summary:
            if line.startswith("Sentiment:"):
                in_summary = False
                m = re.search(r"(\d+) bullish / (\d+) bearish / (\d+) neutral", line)
                if m:
                    result["bullish"] = int(m.group(1))
                    result["bearish"] = int(m.group(2))
                    result["neutral"] = int(m.group(3))
                break
            if line.strip().startswith("-") and len(line.strip()) > 10:
                continue  # skip separator
            summary_lines.append(line)
    summary = "\n".join(summary_lines).strip()
    # Strip <think>...</think> tags leaked from LM Studio
    summary = re.sub(r"<think>.*?</think>\s*", "", summary, flags=re.DOTALL).strip()
    result["summary"] = summary

    # Article blocks: [N] SENTIMENT  — Title\nReason: ...\nDate: ...\nURL: ...
    article_pattern = re.compile(
        r"^\[(\d+)\]\s+(BULLISH|BEARISH|NEUTRAL)\s+—\s+(.+)$"
    )
    current = None
    for line in lines:
        m = article_pattern.match(line)
        if m:
            if current:
                result["articles"].append(current)
            current = {
                "num": int(m.group(1)),
                "sentiment": m.group(2).lower(),
                "title": m.group(3).strip(),
                "reason": "",
                "date": "",
                "url": "",
            }
        elif current:
            if line.startswith("Reason:"):
                current["reason"] = line[7:].strip()
            elif line.startswith("Date:"):
                current["date"] = line[5:].strip()
            elif line.startswith("URL:"):
                current["url"] = line[4:].strip()
    if current:
        result["articles"].append(current)

    return result


# ── HTML template ─────────────────────────────────────────────────────────────

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>News Analysis Dashboard</title>
<style>
  :root {
    --bg: #0d1117;
    --surface: #161b22;
    --border: #30363d;
    --text: #e6edf3;
    --muted: #8b949e;
    --bull: #3fb950;
    --bear: #f85149;
    --neut: #d29922;
    --bull-bg: rgba(63,185,80,.12);
    --bear-bg: rgba(248,81,73,.12);
    --neut-bg: rgba(210,153,34,.12);
    --accent: #58a6ff;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; font-size: 14px; }

  /* Layout */
  .sidebar { position: fixed; top: 0; left: 0; width: 240px; height: 100vh; background: var(--surface); border-right: 1px solid var(--border); overflow-y: auto; padding: 16px 0; }
  .main { margin-left: 240px; padding: 24px; max-width: 1100px; }

  /* Sidebar */
  .sidebar-title { padding: 0 16px 12px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); border-bottom: 1px solid var(--border); margin-bottom: 8px; }
  .file-link { display: block; padding: 8px 16px; color: var(--muted); text-decoration: none; font-size: 12px; border-left: 3px solid transparent; line-height: 1.4; }
  .file-link:hover { color: var(--text); background: rgba(255,255,255,.04); }
  .file-link.active { color: var(--accent); border-left-color: var(--accent); background: rgba(88,166,255,.06); }
  .file-link .fl-ticker { font-weight: 700; font-size: 13px; color: inherit; }
  .file-link .fl-meta { font-size: 11px; color: var(--muted); margin-top: 2px; }
  .file-link.active .fl-meta { color: var(--accent); opacity: .7; }

  /* Header */
  .header { margin-bottom: 24px; }
  .header h1 { font-size: 22px; font-weight: 700; }
  .header .meta { color: var(--muted); font-size: 12px; margin-top: 4px; }
  .provider-badge { display: inline-block; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; background: rgba(88,166,255,.15); color: var(--accent); margin-left: 8px; }

  /* Sentiment bar */
  .sent-row { display: flex; gap: 12px; margin-bottom: 24px; }
  .sent-card { flex: 1; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; text-align: center; }
  .sent-card .count { font-size: 28px; font-weight: 700; }
  .sent-card .label { font-size: 11px; text-transform: uppercase; letter-spacing: .06em; margin-top: 2px; }
  .bull-card { border-color: rgba(63,185,80,.3); }
  .bull-card .count { color: var(--bull); }
  .bull-card .label { color: var(--bull); opacity: .7; }
  .bear-card { border-color: rgba(248,81,73,.3); }
  .bear-card .count { color: var(--bear); }
  .bear-card .label { color: var(--bear); opacity: .7; }
  .neut-card { border-color: rgba(210,153,34,.3); }
  .neut-card .count { color: var(--neut); }
  .neut-card .label { color: var(--neut); opacity: .7; }
  .total-card .count { color: var(--text); }
  .total-card .label { color: var(--muted); }

  /* Sentiment progress bar */
  .sent-bar { height: 6px; border-radius: 3px; background: var(--border); overflow: hidden; margin-bottom: 24px; display: flex; }
  .sent-bar-bull { background: var(--bull); }
  .sent-bar-bear { background: var(--bear); }
  .sent-bar-neut { background: var(--neut); }

  /* Summary */
  .summary-box { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px 20px; margin-bottom: 24px; }
  .summary-box h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); margin-bottom: 10px; }
  .summary-box p { line-height: 1.7; color: var(--text); }

  /* Articles */
  .articles-header { font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); margin-bottom: 12px; }
  .article { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; margin-bottom: 10px; display: flex; gap: 14px; align-items: flex-start; }
  .article:hover { border-color: rgba(88,166,255,.3); }
  .badge { display: inline-flex; align-items: center; justify-content: center; width: 76px; min-width: 76px; padding: 3px 0; border-radius: 4px; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .05em; }
  .badge-bullish { background: var(--bull-bg); color: var(--bull); border: 1px solid rgba(63,185,80,.25); }
  .badge-bearish { background: var(--bear-bg); color: var(--bear); border: 1px solid rgba(248,81,73,.25); }
  .badge-neutral { background: var(--neut-bg); color: var(--neut); border: 1px solid rgba(210,153,34,.25); }
  .article-body { flex: 1; min-width: 0; }
  .article-title { font-weight: 600; font-size: 13px; color: var(--text); margin-bottom: 5px; }
  .article-title a { color: inherit; text-decoration: none; }
  .article-title a:hover { color: var(--accent); }
  .article-reason { color: var(--muted); font-size: 12px; line-height: 1.5; margin-bottom: 4px; }
  .article-meta { font-size: 11px; color: var(--border); }
  .article-num { color: var(--muted); font-size: 11px; min-width: 24px; padding-top: 4px; text-align: right; }

  /* Empty state */
  .empty { text-align: center; padding: 60px 20px; color: var(--muted); }
  .empty h2 { font-size: 18px; margin-bottom: 8px; }

  /* Filter tabs */
  .filter-tabs { display: flex; gap: 8px; margin-bottom: 16px; }
  .filter-tab { padding: 5px 14px; border-radius: 20px; border: 1px solid var(--border); background: transparent; color: var(--muted); font-size: 12px; cursor: pointer; text-decoration: none; }
  .filter-tab:hover { border-color: var(--accent); color: var(--accent); }
  .filter-tab.active { background: var(--accent); color: #000; border-color: var(--accent); font-weight: 600; }
</style>
</head>
<body>

<!-- Sidebar -->
<div class="sidebar">
  <div class="sidebar-title">Analysis Files</div>
  {% for f in files %}
  <a class="file-link {% if f.filename == selected_filename %}active{% endif %}"
     href="/?file={{ f.filename }}&filter={{ current_filter }}">
    <div class="fl-ticker">{{ f.ticker }}</div>
    <div class="fl-meta">{{ f.date }} · {{ f.provider }}</div>
  </a>
  {% else %}
  <div style="padding:16px;color:var(--muted);font-size:12px;">No analysis files found.</div>
  {% endfor %}
</div>

<!-- Main -->
<div class="main">
{% if data %}
  <!-- Header -->
  <div class="header">
    <h1>{{ data.ticker }} <span class="provider-badge">{{ data.provider }}</span></h1>
    <div class="meta">{{ data.date }} · {{ data.filename }}</div>
  </div>

  <!-- Sentiment cards -->
  <div class="sent-row">
    <div class="sent-card bull-card">
      <div class="count">{{ data.bullish }}</div>
      <div class="label">Bullish</div>
    </div>
    <div class="sent-card bear-card">
      <div class="count">{{ data.bearish }}</div>
      <div class="label">Bearish</div>
    </div>
    <div class="sent-card neut-card">
      <div class="count">{{ data.neutral }}</div>
      <div class="label">Neutral</div>
    </div>
    <div class="sent-card total-card">
      <div class="count">{{ data.bullish + data.bearish + data.neutral }}</div>
      <div class="label">Total</div>
    </div>
  </div>

  <!-- Sentiment bar -->
  {% set total = data.bullish + data.bearish + data.neutral %}
  {% if total > 0 %}
  <div class="sent-bar">
    <div class="sent-bar-bull" style="width:{{ (data.bullish / total * 100)|round(1) }}%"></div>
    <div class="sent-bar-bear" style="width:{{ (data.bearish / total * 100)|round(1) }}%"></div>
    <div class="sent-bar-neut" style="width:{{ (data.neutral / total * 100)|round(1) }}%"></div>
  </div>
  {% endif %}

  <!-- Summary -->
  <div class="summary-box">
    <h2>Overall Summary</h2>
    <p>{{ data.summary }}</p>
  </div>

  <!-- Filter tabs -->
  <div class="filter-tabs">
    <a class="filter-tab {% if current_filter == 'all' %}active{% endif %}"
       href="/?file={{ data.filename }}&filter=all">All ({{ data.articles|length }})</a>
    <a class="filter-tab {% if current_filter == 'bullish' %}active{% endif %}"
       href="/?file={{ data.filename }}&filter=bullish">🟢 Bullish ({{ data.bullish }})</a>
    <a class="filter-tab {% if current_filter == 'bearish' %}active{% endif %}"
       href="/?file={{ data.filename }}&filter=bearish">🔴 Bearish ({{ data.bearish }})</a>
    <a class="filter-tab {% if current_filter == 'neutral' %}active{% endif %}"
       href="/?file={{ data.filename }}&filter=neutral">🟡 Neutral ({{ data.neutral }})</a>
  </div>

  <!-- Articles -->
  <div class="articles-header">Article Details</div>
  {% for a in data.articles %}
  {% if current_filter == 'all' or current_filter == a.sentiment %}
  <div class="article">
    <div class="article-num">#{{ a.num }}</div>
    <span class="badge badge-{{ a.sentiment }}">{{ a.sentiment }}</span>
    <div class="article-body">
      <div class="article-title">
        {% if a.url %}
        <a href="{{ a.url }}" target="_blank" rel="noopener">{{ a.title }}</a>
        {% else %}
        {{ a.title }}
        {% endif %}
      </div>
      <div class="article-reason">{{ a.reason }}</div>
      <div class="article-meta">{{ a.date }}</div>
    </div>
  </div>
  {% endif %}
  {% endfor %}

{% else %}
  <div class="empty">
    <h2>No analysis file selected</h2>
    <p>Run <code>python analyze_news.py TICKER</code> to generate analysis, then select a file from the sidebar.</p>
  </div>
{% endif %}
</div>

</body>
</html>
"""


# ── watchlist helpers ─────────────────────────────────────────────────────────

def load_portfolio() -> list:
    if PORTFOLIO_PATH.exists():
        return json.loads(PORTFOLIO_PATH.read_text())
    return []

def save_portfolio(portfolio: list):
    PORTFOLIO_PATH.parent.mkdir(parents=True, exist_ok=True)
    PORTFOLIO_PATH.write_text(json.dumps(portfolio, ensure_ascii=False, indent=2))


WATCHLIST_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Watchlist</title>
<style>
  :root { --bg:#0d1117; --surface:#161b22; --border:#30363d; --text:#e6edf3; --muted:#8b949e; --accent:#58a6ff; --danger:#f85149; --green:#3fb950; }
  * { box-sizing:border-box; margin:0; padding:0; }
  body { background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; font-size:14px; padding:32px; }
  h1 { font-size:20px; margin-bottom:24px; }
  h1 a { color:var(--muted); font-size:13px; font-weight:400; margin-left:12px; text-decoration:none; }
  h1 a:hover { color:var(--accent); }
  .card { background:var(--surface); border:1px solid var(--border); border-radius:8px; padding:20px; max-width:500px; margin-bottom:24px; }
  .ticker-row { display:flex; align-items:center; justify-content:space-between; padding:10px 0; border-bottom:1px solid var(--border); }
  .ticker-row:last-child { border-bottom:none; }
  .ticker { font-weight:700; font-size:15px; letter-spacing:.05em; }
  .del-btn { background:none; border:1px solid var(--danger); color:var(--danger); border-radius:4px; padding:3px 10px; font-size:12px; cursor:pointer; }
  .del-btn:hover { background:rgba(248,81,73,.12); }
  .add-row { display:flex; gap:8px; margin-top:12px; }
  .add-input { flex:1; background:var(--bg); border:1px solid var(--border); border-radius:6px; padding:8px 12px; color:var(--text); font-size:14px; }
  .add-input:focus { outline:none; border-color:var(--accent); }
  .add-btn { background:var(--accent); color:#000; border:none; border-radius:6px; padding:8px 16px; font-weight:600; cursor:pointer; font-size:14px; }
  .add-btn:hover { opacity:.85; }
  .empty { color:var(--muted); padding:12px 0; }
</style>
</head>
<body>
<h1>Watchlist <a href="/">← 返回分析頁</a></h1>
<div class="card">
  {% if portfolio %}
    {% for item in portfolio %}
    <div class="ticker-row">
      <span class="ticker">{{ item.ticker }}</span>
      <form method="POST" action="/watchlist/remove" style="display:inline">
        <input type="hidden" name="ticker" value="{{ item.ticker }}">
        <button class="del-btn" type="submit">移除</button>
      </form>
    </div>
    {% endfor %}
  {% else %}
    <p class="empty">尚無股票，請新增。</p>
  {% endif %}
  <form class="add-row" method="POST" action="/watchlist/add">
    <input class="add-input" name="ticker" placeholder="輸入股票代號，如 AAPL" autocomplete="off" autofocus>
    <button class="add-btn" type="submit">新增</button>
  </form>
</div>
</body>
</html>
"""


# ── routes ────────────────────────────────────────────────────────────────────

@app.route("/watchlist")
@requires_auth
def watchlist():
    return render_template_string(WATCHLIST_TEMPLATE, portfolio=load_portfolio())

@app.route("/watchlist/add", methods=["POST"])
@requires_auth
def watchlist_add():
    ticker = request.form.get("ticker", "").strip().upper()
    if ticker:
        portfolio = load_portfolio()
        if not any(h["ticker"] == ticker for h in portfolio):
            portfolio.append({"ticker": ticker})
            save_portfolio(portfolio)
    return redirect(url_for("watchlist"))

@app.route("/watchlist/remove", methods=["POST"])
@requires_auth
def watchlist_remove():
    ticker = request.form.get("ticker", "").strip().upper()
    if ticker:
        portfolio = [h for h in load_portfolio() if h["ticker"] != ticker]
        save_portfolio(portfolio)
    return redirect(url_for("watchlist"))

@app.route("/")
@requires_auth
def index():
    files_raw = list_analysis_files()
    files_parsed = [parse_analysis(f) for f in files_raw]

    selected_filename = request.args.get("file", "")
    current_filter = request.args.get("filter", "all")

    # Auto-select newest if none chosen
    if not selected_filename and files_parsed:
        selected_filename = files_parsed[0]["filename"]

    data = None
    for f in files_parsed:
        if f["filename"] == selected_filename:
            data = f
            break

    return render_template_string(
        TEMPLATE,
        files=files_parsed,
        data=data,
        selected_filename=selected_filename,
        current_filter=current_filter,
    )


if __name__ == "__main__":
    print("Dashboard → http://localhost:5100")
    app.run(host="0.0.0.0", port=5100, debug=False)
