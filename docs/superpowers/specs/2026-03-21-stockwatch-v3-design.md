# StockWatch v3 — Design Spec
Date: 2026-03-21
Revision: 3 (post spec-review fixes, round 2)

## Overview

Build a new dashboard (`stockwatch-ui`) using Next.js 14 + shadcn/ui that replaces
the Python-generated static HTML. The existing pipeline (`scrape_news.py`,
`daily_log.json`, `portfolio.json`) is **not modified**. v3 runs alongside v1/v2.

## Goals

- Real-time stock prices via TradingView Ticker Tape widget (no backend involvement)
- Click any ticker badge → TradingView chart Dialog popup
- Custom watchlist stored in `watchlist.json` (independent from `portfolio.json`)
- News data always fresh (SSR reads `daily_log.json` on every request)
- shadcn/ui component system for consistent design

## Non-Goals

- Modifying `scrape_news.py`, `monitor.py`, `portfolio.json`, or `daily_log.json`
- User authentication / multiple users
- Historical chart data beyond TradingView's widget

---

## Architecture

### Project Location
```
/home/ubuntu/projects/stockwatch-ui/
```

### Directory Structure
```
stockwatch-ui/
├── app/
│   ├── page.tsx                  # Main dashboard (SSR)
│   ├── layout.tsx                # Root layout with TailwindCSS
│   └── api/
│       ├── news/route.ts         # GET /api/news
│       └── watchlist/route.ts    # GET / POST / DELETE /api/watchlist
├── components/
│   ├── ticker-bar.tsx            # TradingView Ticker Tape (Client Component)
│   ├── sector-grid.tsx           # News grouped by sector
│   ├── news-card.tsx             # Single news card with Collapsible
│   ├── chart-dialog.tsx          # TradingView chart modal (Client Component)
│   └── watchlist-manager.tsx     # Sheet + Command for managing tickers
├── lib/
│   ├── news.ts                   # Reads daily_log.json + portfolio.json, groups by sector
│   └── watchlist.ts              # CRUD for watchlist.json (runtime fs only)
└── watchlist.json                # User's custom ticker list (auto-created if missing)
```

### Data Sources

| File | Absolute Path | Purpose |
|---|---|---|
| `daily_log.json` | `/home/ubuntu/projects/browser_research/daily_log.json` | News entries |
| `portfolio.json` | `/home/ubuntu/projects/stockwatchlist/portfolio.json` | Sector + name metadata per ticker |
| `watchlist.json` | `/home/ubuntu/projects/stockwatch-ui/watchlist.json` | User's display watchlist |

### Data Flow
```
daily_log.json  ──┐
                   ├──→ lib/news.ts (join on ticker) ──→ page.tsx (direct import, SSR)
portfolio.json  ──┘                                  └──→ /api/news (client-callable)
watchlist.json ──→ /api/watchlist ──→ ticker-bar + sector filter
Click ticker badge ──→ chart-dialog (TradingView widget, Client Component)
Add/remove ticker  ──→ POST/DELETE /api/watchlist ──→ watchlist.json
```

**Note:** `page.tsx` imports `lib/news.ts` directly as a server-side module — it does NOT
fetch `http://localhost/api/news` (self-fetch anti-pattern). The `/api/news` route exists
as a separate client-callable endpoint for future use.

---

## Page Layout (Layout B)

```
┌─────────────────────────────────────────────────────┐
│  TradingView Ticker Tape  (sticky top, real-time)    │
├─────────────────────────────────────────────────────┤
│  StockWatch  [N news] [N tickers] [↑N] [↓N]   [⚙️] │
├─────────────────────────────────────────────────────┤
│  [Technology] [Semiconductor] [Consumer Cyclical]... │  ← ScrollArea horizontal
├─────────────────────────────────────────────────────┤
│  Technology                                  103 則  │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐          │
│  │[MU] 看漲 │  │[NVDA] 漲 │  │[AAPL] 漲 │         │
│  │ 美光Q1.. │  │Blackwell │  │Apple Int │          │
│  │ 摘要 ↓  │  │ 摘要 ↓  │  │ 摘要 ↓  │          │
│  └──────────┘  └──────────┘  └──────────┘          │
└─────────────────────────────────────────────────────┘
```

Click `[MU]` badge → `Dialog` opens with TradingView chart for MU.

---

## Components

| Component | shadcn/ui | Notes |
|---|---|---|
| News card | `Card`, `CardHeader`, `CardContent` | One card per news item |
| Sentiment | `Badge` | bull=amber, bear=red, neutral=zinc |
| Summary expand | `Collapsible` | Shows Chinese summary |
| Chart popup | `Dialog` | TradingView Advanced Chart widget (script-based) |
| Watchlist panel | `Sheet` + `Command` | Right slide-out, searchable |
| Sector filter | `Tabs` wrapped in `ScrollArea` | Horizontal scroll for 6-8+ sectors |
| Top stats | custom | Total news, tickers, bull/bear counts |

---

## API Design

### GET /api/news

Reads `daily_log.json` + `portfolio.json` at request time using `fs.readFileSync`.
Filters to only `type === "news"` entries (excludes `type === "filing"`).
Joins on `ticker` to get `sector` and `name` from `portfolio.json`.
Tickers not found in `portfolio.json`, or whose `sector` field is falsy (null, undefined,
or empty string `""`), fall into sector `"Other"`.
Returns news from the past 3 days: filter by the outer date keys of `daily_log.json`
(ISO date strings, e.g. `"2026-03-19"`), sorted descending. Do NOT parse the entry-level
`date` field (raw Finviz format, not normalised). Keep the 3 most recent date keys.
Deduplicate by URL, then keep the 15 most recent entries per ticker (preserving
newest-day-first order from the outer key sort).

`stats.tickers` = count of unique tickers present in the filtered news response.

```typescript
Response: {
  sectors: {
    [sector: string]: {           // sector="" or null → "Other"
      ticker: string
      name: string                // from portfolio.json; fallback to ticker symbol
      news: {
        title: string             // English original
        zh_title: string          // First sentence of summary; fallback to title if paywall/empty
        summary: string           // Full Chinese summary (may be "（文章內容無法取得，請點連結查看）")
        sentiment: "bullish" | "bearish" | "neutral"
        source: string
        date: string              // Raw Finviz format: "Today 06:10AM" or "Mar-19-26 08:49PM" — not normalised
        url: string
      }[]
    }[]
  }
  stats: {
    total: number                 // total news items in response
    tickers: number               // unique ticker count in response (not watchlist count)
    bull: number
    bear: number
  }
}
```

**Error responses:**
- `500 { error: "data unavailable" }` if `daily_log.json` or `portfolio.json` is missing or malformed JSON

**zh_title extraction rule:**
```typescript
function extractZhTitle(summary: string, fallback: string): string {
  const PAYWALL = "（文章內容無法取得，請點連結查看）"
  if (!summary || summary === PAYWALL) return fallback
  const first = summary.split(/[。\n]/)[0]
  return first.length > 60 ? first.slice(0, 60) + "…" : first
}
```

### GET /api/watchlist
```typescript
Response: { tickers: { symbol: string; name: string }[] }
```

### POST /api/watchlist
```typescript
Body:     { symbol: string; name: string }
Response: { tickers: { symbol: string; name: string }[] }  // full updated list
Errors:   400 if symbol missing; 409 if symbol already exists
```

### DELETE /api/watchlist?symbol=NVDA
```typescript
Response: { tickers: { symbol: string; name: string }[] }  // full updated list
Errors:   400 if symbol query param missing; 404 if symbol not found
```

---

## watchlist.json

**Initialization:** Lazy — `lib/watchlist.ts` catches `ENOENT` on `fs.readFileSync` and
returns `[]`, writing an empty array to disk on first write. No separate startup hook.
All reads and writes use `fs.readFileSync` / `fs.writeFileSync` at runtime — never
a static `import` (which would bundle the file at build time and break writes).

**Known limitation:** No file locking. Concurrent POST/DELETE requests may race. Acceptable for
single-user personal dashboard.

**Seed:** At first run, the user can manually copy track_news tickers from `portfolio.json` (e.g. AMD, AMZN, ASTS, GOOG, MU, NFLX, etc.). Or leave empty and add via UI.

Example:
```json
[
  { "symbol": "AMD",  "name": "Advanced Micro Devices" },
  { "symbol": "AMZN", "name": "Amazon.com, Inc." },
  { "symbol": "MU",   "name": "Micron Technology" },
  { "symbol": "TSLA", "name": "Tesla, Inc." }
]
```

---

## TradingView Integration

### Ticker Tape (top bar — Client Component)

Use `next/script` with `strategy="afterInteractive"` or `useEffect` + DOM insertion.
Do **not** use a raw `<script>` tag inside JSX (stripped by React sanitization).

```tsx
'use client'
import { useEffect, useRef } from 'react'

export function TickerBar({ tickers }: { tickers: { symbol: string; name: string }[] }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!ref.current) return
    ref.current.innerHTML = ''          // clear before re-inserting to prevent duplicates
    const script = document.createElement('script')
    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-ticker-tape.js'
    script.async = true
    // Use script.text (not innerHTML) for inline script content per HTML spec
    // proName with bare symbol may silently fail for some tickers; title is used as fallback label
    script.text = JSON.stringify({
      symbols: tickers.map(t => ({ proName: `NASDAQ:${t.symbol}`, title: t.symbol })),
      colorTheme: 'dark',
      isTransparent: false,
      displayMode: 'adaptive',
      locale: 'en'
    })
    ref.current.appendChild(script)
  }, [JSON.stringify(tickers)])        // stable dep: re-run only when ticker list actually changes
  return <div ref={ref} className="tradingview-widget-container" />
}
```

**Note on `proName`:** The Ticker Tape widget requires exchange-prefixed symbols (`NASDAQ:MU`).
Since `watchlist.json` does not store exchange info, use `NASDAQ:` as default prefix. Tickers
on NYSE/Arca (e.g. XLF, AMZN) may need manual override — acceptable for a personal dashboard.

### Chart Dialog (Client Component)

Use the TradingView Advanced Chart **widget script**, not the deprecated `widgetembed` iframe URL.

```tsx
'use client'
export function ChartDialog({ ticker, open, onClose }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open || !ref.current) return
    ref.current.innerHTML = ''
    const container = document.createElement('div')
    container.className = 'tradingview-widget-container__widget'
    ref.current.appendChild(container)
    const script = document.createElement('script')
    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js'
    script.async = true
    script.text = JSON.stringify({
      symbol: ticker,   // TradingView Advanced Chart auto-resolves exchange (e.g. "MU" → NASDAQ:MU)
      theme: 'dark',
      width: '100%',
      height: 500,
      locale: 'en'
    })
    ref.current.appendChild(script)
  }, [open, ticker])
  return (
    <Dialog open={open} onOpenChange={onClose}>
      <DialogContent className="max-w-3xl">
        <div ref={ref} />
      </DialogContent>
    </Dialog>
  )
}
```

**Exchange prefix:** Pass bare ticker symbol (e.g. `"MU"`, `"TSM"`) — TradingView auto-resolves the exchange. Avoids the NASDAQ/NYSE/Arca mapping problem.

---

## Deployment

```bash
cd /home/ubuntu/projects/stockwatch-ui
npm run build

# Use ecosystem.config.js so PORT persists across pm2 restart/reload
cat > ecosystem.config.js << 'EOF'
module.exports = {
  apps: [{ name: 'stockwatch-ui', script: 'npm', args: 'start', env: { PORT: 8083 } }]
}
EOF
pm2 start ecosystem.config.js
pm2 save   # persist across reboots

# Open firewall
sudo iptables -I INPUT 7 -p tcp --dport 8083 -j ACCEPT
```

Access at: `http://92.5.115.127:8083`

Runs alongside:
- `dashboard.html` at port 8081 (v1/v2 static files)

---

## Out of Scope (future)

- Search / keyword filter across all news
- Light mode toggle
- Persistent sector tab selection
- Finnhub price data in sidebar
- Content Security Policy headers for TradingView domains
