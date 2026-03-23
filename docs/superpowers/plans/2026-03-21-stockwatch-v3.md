# StockWatch v3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Next.js 14 + shadcn/ui dashboard at `/home/ubuntu/projects/stockwatch-ui` that reads from the existing Python pipeline's `daily_log.json` and serves real-time stock prices via TradingView widgets on port 8083.

**Architecture:** Next.js App Router with SSR for news data (direct `lib/news.ts` import in `page.tsx`), API routes for watchlist CRUD, and Client Components for TradingView widgets. No modification to existing Python pipeline or v1/v2 dashboards.

**Tech Stack:** Next.js 14, TypeScript, Tailwind CSS, shadcn/ui, TradingView widgets, pm2

---

## File Map

| File | Responsibility |
|---|---|
| `app/layout.tsx` | Root layout, global fonts, dark theme |
| `app/page.tsx` | Main SSR page — calls `lib/news.ts` directly, renders all sections |
| `app/api/news/route.ts` | GET /api/news — client-callable news endpoint |
| `app/api/watchlist/route.ts` | GET / POST / DELETE /api/watchlist |
| `lib/news.ts` | Read + join `daily_log.json` + `portfolio.json`, return typed NewsResponse |
| `lib/watchlist.ts` | Read/write `watchlist.json` with lazy init and ENOENT handling |
| `lib/types.ts` | Shared TypeScript types |
| `components/ticker-bar.tsx` | TradingView Ticker Tape Client Component |
| `components/sector-grid.tsx` | Sector tabs + card grid |
| `components/news-card.tsx` | shadcn Card + Collapsible for single news item |
| `components/chart-dialog.tsx` | TradingView Advanced Chart in shadcn Dialog |
| `components/watchlist-manager.tsx` | shadcn Sheet + Command for add/remove tickers |
| `components/stats-bar.tsx` | Total news / tickers / bull / bear counts |
| `components/dashboard-client.tsx` | Client shell: manages chart/watchlist state |
| `watchlist.json` | Seed file created in Task 1 |
| `ecosystem.config.js` | pm2 config with PORT=8083 |

---

## Task 1: Project Scaffold

**Files:**
- Create: `/home/ubuntu/projects/stockwatch-ui/` (via npx)
- Create: `watchlist.json`
- Create: `ecosystem.config.js`

- [ ] **Step 1: Create Next.js project**

```bash
cd /home/ubuntu/projects
npx create-next-app@latest stockwatch-ui \
  --typescript --tailwind --app \
  --no-src-dir --no-eslint --import-alias "@/*"
cd stockwatch-ui
```

Expected: project created, `npm run dev` works on port 3000.

- [ ] **Step 2: Install shadcn/ui**

```bash
npx shadcn@latest init --defaults --base-color zinc
```

- [ ] **Step 3: Add required shadcn/ui components**

```bash
npx shadcn@latest add card badge button collapsible dialog sheet command separator scroll-area tabs
```

- [ ] **Step 4: Create seed watchlist.json**

```bash
cat > watchlist.json << 'EOF'
[
  { "symbol": "AMD",  "name": "Advanced Micro Devices" },
  { "symbol": "AMZN", "name": "Amazon.com, Inc." },
  { "symbol": "GOOG", "name": "Alphabet Inc." },
  { "symbol": "MU",   "name": "Micron Technology" },
  { "symbol": "NFLX", "name": "Netflix, Inc." },
  { "symbol": "TSLA", "name": "Tesla, Inc." }
]
EOF
```

- [ ] **Step 5: Create pm2 ecosystem config**

```js
// ecosystem.config.js
module.exports = {
  apps: [{
    name: 'stockwatch-ui',
    script: 'npm',
    args: 'start',
    cwd: '/home/ubuntu/projects/stockwatch-ui',
    env: { PORT: 8083, NODE_ENV: 'production' }
  }]
}
```

- [ ] **Step 6: Verify dev server starts**

```bash
npm run dev
# Expected: ready on http://localhost:3000
```

- [ ] **Step 7: Commit**

```bash
git init && git add -A
git commit -m "feat: scaffold Next.js 14 + shadcn/ui project"
```

---

## Task 2: Types + lib/news.ts

**Files:**
- Create: `lib/types.ts`
- Create: `lib/news.ts`

- [ ] **Step 1: Create shared types**

```typescript
// lib/types.ts
export interface NewsItem {
  title: string
  zh_title: string
  summary: string
  sentiment: 'bullish' | 'bearish' | 'neutral'
  source: string
  date: string   // raw Finviz format, not normalised
  url: string
}

export interface TickerNews {
  ticker: string
  name: string
  news: NewsItem[]
}

export interface NewsResponse {
  sectors: Record<string, TickerNews[]>
  stats: {
    total: number
    tickers: number
    bull: number
    bear: number
  }
}

export interface WatchlistEntry {
  symbol: string
  name: string
}
```

- [ ] **Step 2: Write lib/news.ts**

```typescript
// lib/news.ts
import fs from 'fs'
import path from 'path'
import { NewsResponse, NewsItem, TickerNews } from './types'

const DAILY_LOG   = '/home/ubuntu/projects/browser_research/daily_log.json'
const PORTFOLIO   = '/home/ubuntu/projects/stockwatchlist/portfolio.json'
const PAYWALL     = '（文章內容無法取得，請點連結查看）'
const MAX_PER_TICKER = 15
const DAYS = 3

function extractZhTitle(summary: string, fallback: string): string {
  if (!summary || summary === PAYWALL) return fallback
  const first = summary.split(/[。\n]/)[0]
  return first.length > 60 ? first.slice(0, 60) + '…' : first
}

export function getNews(): NewsResponse {
  const log: Record<string, any[]> = JSON.parse(fs.readFileSync(DAILY_LOG, 'utf-8'))
  const portfolio: any[] = JSON.parse(fs.readFileSync(PORTFOLIO, 'utf-8'))

  // Build ticker → { name, sector } map from portfolio
  const meta: Record<string, { name: string; sector: string }> = {}
  for (const h of portfolio) {
    meta[h.ticker] = {
      name:   h.name || h.ticker,
      sector: h.sector || h.category || '',
    }
  }

  // Get the 3 most recent date keys
  const dateKeys = Object.keys(log).sort().reverse().slice(0, DAYS)

  // Collect + deduplicate news per ticker
  const byTicker: Record<string, NewsItem[]> = {}
  const seen = new Set<string>()

  for (const dateKey of dateKeys) {
    for (const entry of log[dateKey]) {
      if (entry.type !== 'news') continue
      const dedupeKey = `${entry.ticker}::${entry.url || entry.title || ''}`
      if (seen.has(dedupeKey)) continue
      seen.add(dedupeKey)

      const ticker = entry.ticker as string
      if (!byTicker[ticker]) byTicker[ticker] = []
      if (byTicker[ticker].length >= MAX_PER_TICKER) continue

      byTicker[ticker].push({
        title:     entry.title   || '',
        zh_title:  extractZhTitle(entry.summary || '', entry.title || ''),
        summary:   entry.summary || '',
        sentiment: entry.sentiment || 'neutral',
        source:    entry.source   || '',
        date:      entry.date     || '',
        url:       entry.url      || '#',
      })
    }
  }

  // Group by sector
  const sectors: Record<string, TickerNews[]> = {}
  let total = 0, bull = 0, bear = 0
  const tickerSet = new Set<string>()

  for (const [ticker, news] of Object.entries(byTicker)) {
    if (news.length === 0) continue
    const m = meta[ticker]
    const sector = (m?.sector || '') || 'Other'
    const name   = m?.name || ticker

    if (!sectors[sector]) sectors[sector] = []
    sectors[sector].push({ ticker, name, news })

    tickerSet.add(ticker)
    total += news.length
    bull  += news.filter(n => n.sentiment === 'bullish').length
    bear  += news.filter(n => n.sentiment === 'bearish').length
  }

  // Sort each sector's tickers by news count desc
  for (const sec of Object.values(sectors)) {
    sec.sort((a, b) => b.news.length - a.news.length)
  }

  return { sectors, stats: { total, tickers: tickerSet.size, bull, bear } }
}
```

- [ ] **Step 3: Smoke-test the function**

```bash
npx tsx -e "import { getNews } from './lib/news'; const r = getNews(); console.log(r.stats)"
```

Expected: `stats: { total: ~220, tickers: ~18, bull: ~70, bear: ~57 }`

- [ ] **Step 4: Commit**

```bash
git add lib/types.ts lib/news.ts
git commit -m "feat: add lib/news.ts with daily_log + portfolio join"
```

---

## Task 3: lib/watchlist.ts + /api/watchlist

**Files:**
- Create: `lib/watchlist.ts`
- Create: `app/api/watchlist/route.ts`

- [ ] **Step 1: Write lib/watchlist.ts**

```typescript
// lib/watchlist.ts
import fs from 'fs'
import path from 'path'
import { WatchlistEntry } from './types'

const WATCHLIST_PATH = path.join(process.cwd(), 'watchlist.json')

export function readWatchlist(): WatchlistEntry[] {
  try {
    return JSON.parse(fs.readFileSync(WATCHLIST_PATH, 'utf-8'))
  } catch (e: any) {
    if (e.code === 'ENOENT') {
      writeWatchlist([])
      return []
    }
    throw e
  }
}

export function writeWatchlist(tickers: WatchlistEntry[]): void {
  fs.writeFileSync(WATCHLIST_PATH, JSON.stringify(tickers, null, 2), 'utf-8')
}
```

- [ ] **Step 2: Write /api/watchlist route**

```typescript
// app/api/watchlist/route.ts
import { NextRequest, NextResponse } from 'next/server'
import { readWatchlist, writeWatchlist } from '@/lib/watchlist'

export async function GET() {
  return NextResponse.json({ tickers: readWatchlist() })
}

export async function POST(req: NextRequest) {
  const body = await req.json().catch(() => null)
  if (!body?.symbol) {
    return NextResponse.json({ error: 'symbol required' }, { status: 400 })
  }
  const list = readWatchlist()
  if (list.some(t => t.symbol === body.symbol)) {
    return NextResponse.json({ error: 'already exists' }, { status: 409 })
  }
  list.push({ symbol: body.symbol.toUpperCase(), name: body.name || body.symbol })
  writeWatchlist(list)
  return NextResponse.json({ tickers: list })
}

export async function DELETE(req: NextRequest) {
  const symbol = req.nextUrl.searchParams.get('symbol')
  if (!symbol) {
    return NextResponse.json({ error: 'symbol required' }, { status: 400 })
  }
  const list = readWatchlist()
  const idx = list.findIndex(t => t.symbol === symbol.toUpperCase())
  if (idx === -1) {
    return NextResponse.json({ error: 'not found' }, { status: 404 })
  }
  list.splice(idx, 1)
  writeWatchlist(list)
  return NextResponse.json({ tickers: list })
}
```

- [ ] **Step 3: Test the API with curl**

Start dev server in another terminal: `npm run dev`

```bash
# GET
curl http://localhost:3000/api/watchlist

# POST
curl -X POST http://localhost:3000/api/watchlist \
  -H "Content-Type: application/json" \
  -d '{"symbol":"NVDA","name":"NVIDIA"}'

# DELETE
curl -X DELETE "http://localhost:3000/api/watchlist?symbol=NVDA"

# Error: duplicate
curl -X POST http://localhost:3000/api/watchlist \
  -H "Content-Type: application/json" \
  -d '{"symbol":"AMD","name":"AMD"}'
# Expected: 409
```

- [ ] **Step 4: Commit**

```bash
git add lib/watchlist.ts app/api/watchlist/route.ts
git commit -m "feat: add watchlist lib and API route"
```

---

## Task 4: /api/news route

**Files:**
- Create: `app/api/news/route.ts`

- [ ] **Step 1: Write the route**

```typescript
// app/api/news/route.ts
import { NextResponse } from 'next/server'
import { getNews } from '@/lib/news'

export async function GET() {
  try {
    const data = getNews()
    return NextResponse.json(data)
  } catch (e) {
    console.error('[api/news]', e)
    return NextResponse.json({ error: 'data unavailable' }, { status: 500 })
  }
}
```

- [ ] **Step 2: Test**

```bash
curl http://localhost:3000/api/news | python3 -m json.tool | head -40
# Expected: { sectors: {...}, stats: { total: ~220, ... } }
```

- [ ] **Step 3: Commit**

```bash
git add app/api/news/route.ts
git commit -m "feat: add GET /api/news route"
```

---

## Task 5: TickerBar Component

**Files:**
- Create: `components/ticker-bar.tsx`

- [ ] **Step 1: Write the component**

```tsx
// components/ticker-bar.tsx
'use client'
import { useEffect, useRef } from 'react'
import { WatchlistEntry } from '@/lib/types'

interface Props {
  tickers: WatchlistEntry[]
}

export function TickerBar({ tickers }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const tickersKey = JSON.stringify(tickers)

  useEffect(() => {
    if (!ref.current) return
    ref.current.innerHTML = ''
    const script = document.createElement('script')
    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-ticker-tape.js'
    script.async = true
    script.text = JSON.stringify({
      symbols: tickers.map(t => ({
        proName: `NASDAQ:${t.symbol}`,
        title: t.symbol,
      })),
      colorTheme: 'dark',
      isTransparent: false,
      displayMode: 'adaptive',
      locale: 'en',
    })
    ref.current.appendChild(script)
  }, [tickersKey]) // re-run only when ticker list changes

  return (
    <div className="w-full border-b border-zinc-800 bg-zinc-950">
      <div ref={ref} className="tradingview-widget-container" />
    </div>
  )
}
```

- [ ] **Step 2: Verify in browser**

Add `<TickerBar tickers={[{symbol:'MU',name:'Micron'},{symbol:'NVDA',name:'NVIDIA'}]} />` to `app/page.tsx` temporarily.

Expected: TradingView ticker tape appears, shows live prices.

- [ ] **Step 3: Commit**

```bash
git add components/ticker-bar.tsx
git commit -m "feat: add TradingView TickerBar client component"
```

---

## Task 6: ChartDialog Component

**Files:**
- Create: `components/chart-dialog.tsx`

- [ ] **Step 1: Write the component**

```tsx
// components/chart-dialog.tsx
'use client'
import { useEffect, useRef } from 'react'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'

interface Props {
  ticker: string | null
  onClose: () => void
}

export function ChartDialog({ ticker, onClose }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const open = !!ticker

  useEffect(() => {
    if (!open || !ref.current) return
    ref.current.innerHTML = ''
    const widget = document.createElement('div')
    widget.className = 'tradingview-widget-container__widget'
    ref.current.appendChild(widget)

    const script = document.createElement('script')
    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js'
    script.async = true
    script.text = JSON.stringify({
      symbol: ticker,
      theme: 'dark',
      width: '100%',
      height: 500,
      locale: 'en',
      hide_side_toolbar: false,
      allow_symbol_change: true,
    })
    ref.current.appendChild(script)
  }, [open, ticker])

  return (
    <Dialog open={open} onOpenChange={v => { if (!v) onClose() }}>
      <DialogContent className="max-w-3xl p-0 overflow-hidden bg-zinc-900 border-zinc-700">
        <DialogHeader className="px-4 pt-4">
          <DialogTitle className="font-mono text-zinc-200">{ticker}</DialogTitle>
        </DialogHeader>
        <div ref={ref} className="w-full" style={{ minHeight: 500 }} />
      </DialogContent>
    </Dialog>
  )
}
```

- [ ] **Step 2: Test manually**

Add a button to `page.tsx` that sets `ticker = "MU"` and renders `<ChartDialog ticker={ticker} onClose={() => setTicker(null)} />`.

Expected: Dialog opens with TradingView Advanced Chart for MU.

- [ ] **Step 3: Commit**

```bash
git add components/chart-dialog.tsx
git commit -m "feat: add TradingView ChartDialog client component"
```

---

## Task 7: NewsCard Component

**Files:**
- Create: `components/news-card.tsx`

- [ ] **Step 1: Write the component**

```tsx
// components/news-card.tsx
'use client'
import { useState } from 'react'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { ChevronDown } from 'lucide-react'
import { NewsItem } from '@/lib/types'

const SENTIMENT_STYLES = {
  bullish: 'bg-amber-900/50 text-amber-400 border-amber-700',
  bearish: 'bg-rose-900/50 text-rose-400 border-rose-700',
  neutral: 'bg-zinc-800 text-zinc-400 border-zinc-700',
}

const BORDER_STYLES = {
  bullish: 'border-l-amber-500',
  bearish: 'border-l-rose-500',
  neutral: 'border-l-zinc-600',
}

const PAYWALL = '（文章內容無法取得，請點連結查看）'

interface Props {
  item: NewsItem
  ticker: string
  onTickerClick: (ticker: string) => void
}

export function NewsCard({ item, ticker, onTickerClick }: Props) {
  const [open, setOpen] = useState(false)
  const hasSummary = !!item.summary && item.summary !== PAYWALL
  const sentClass = SENTIMENT_STYLES[item.sentiment] ?? SENTIMENT_STYLES.neutral
  const borderClass = BORDER_STYLES[item.sentiment] ?? BORDER_STYLES.neutral

  const sentLabel = { bullish: '看漲', bearish: '看跌', neutral: '中立' }[item.sentiment] ?? '中立'

  return (
    <Card className={`border-l-2 ${borderClass} bg-zinc-900 border-zinc-800 hover:bg-zinc-800/70 transition-colors`}>
      <CardContent className="pt-3 pb-2 px-4">
        {/* Meta row */}
        <div className="flex items-center gap-2 mb-2 flex-wrap">
          <button
            onClick={() => onTickerClick(ticker)}
            className="font-mono text-[10px] font-semibold text-sky-400 bg-zinc-800 border border-zinc-700 px-2 py-0.5 rounded hover:bg-zinc-700 transition-colors"
          >
            {ticker}
          </button>
          <Badge className={`text-[9px] px-2 py-0 h-5 border ${sentClass}`} variant="outline">
            {sentLabel}
          </Badge>
          <span className="ml-auto font-mono text-[10px] text-zinc-600">{item.date}</span>
        </div>

        {/* Chinese title */}
        <a
          href={item.url}
          target="_blank"
          rel="noopener noreferrer"
          className="block text-[13px] font-semibold leading-snug text-zinc-100 hover:text-amber-400 transition-colors mb-1"
          style={{ fontFamily: "'Noto Serif TC', serif" }}
        >
          {item.zh_title}
        </a>

        {/* English subtitle */}
        <p className="text-[11px] text-zinc-500 leading-snug line-clamp-2 mb-2">
          {item.title}
        </p>

        {/* Footer */}
        <div className="flex items-center justify-between">
          <span className="font-mono text-[9px] text-zinc-600 uppercase tracking-wide">
            {item.source}
          </span>
          {hasSummary && (
            <Collapsible open={open} onOpenChange={setOpen}>
              <CollapsibleTrigger className="flex items-center gap-1 font-mono text-[10px] text-zinc-500 hover:text-zinc-300 transition-colors">
                摘要
                <ChevronDown className={`h-3 w-3 transition-transform ${open ? 'rotate-180' : ''}`} />
              </CollapsibleTrigger>
              <CollapsibleContent>
                <p className="mt-2 text-[12px] leading-relaxed text-zinc-400 whitespace-pre-wrap border-t border-zinc-800 pt-2">
                  {item.summary}
                </p>
              </CollapsibleContent>
            </Collapsible>
          )}
        </div>
      </CardContent>
    </Card>
  )
}
```

- [ ] **Step 2: Add Noto Serif TC font to layout.tsx**

```tsx
// app/layout.tsx — add to <head>:
<link
  href="https://fonts.googleapis.com/css2?family=Noto+Serif+TC:wght@400;600;700&display=swap"
  rel="stylesheet"
/>
```

- [ ] **Step 3: Commit**

```bash
git add components/news-card.tsx app/layout.tsx
git commit -m "feat: add NewsCard with shadcn Card + Collapsible"
```

---

## Task 8: SectorGrid + StatsBar Components

**Files:**
- Create: `components/stats-bar.tsx`
- Create: `components/sector-grid.tsx`

- [ ] **Step 1: Write StatsBar**

```tsx
// components/stats-bar.tsx
interface Props {
  total: number
  tickers: number
  bull: number
  bear: number
  generatedAt: string
}

export function StatsBar({ total, tickers, bull, bear, generatedAt }: Props) {
  return (
    <div className="flex items-center gap-6 px-6 py-3 border-b border-zinc-800">
      <span className="font-serif text-xl font-semibold text-zinc-100">StockWatch</span>
      <div className="flex items-center gap-4 ml-2">
        {[
          { n: total,   label: '則新聞',  color: 'text-zinc-300' },
          { n: tickers, label: '支股票',  color: 'text-zinc-300' },
          { n: bull,    label: '看漲',    color: 'text-amber-400' },
          { n: bear,    label: '看跌',    color: 'text-rose-400' },
        ].map(({ n, label, color }) => (
          <div key={label} className="flex items-baseline gap-1">
            <span className={`font-mono text-xl font-medium ${color}`}>{n}</span>
            <span className="text-[11px] text-zinc-500">{label}</span>
          </div>
        ))}
      </div>
      <span className="ml-auto font-mono text-[11px] text-zinc-600">產生：{generatedAt}</span>
    </div>
  )
}
```

- [ ] **Step 2: Write SectorGrid**

```tsx
// components/sector-grid.tsx
'use client'
import { useState } from 'react'
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs'
import { ScrollArea, ScrollBar } from '@/components/ui/scroll-area'
import { NewsCard } from './news-card'
import { TickerNews } from '@/lib/types'

const SECTOR_ORDER = [
  'Technology', 'Communication Services', 'Consumer Cyclical',
  'Financial Services', 'Industrials', 'Healthcare',
  'Basic Materials', 'Digital Assets', 'ETF', 'Other',
]

interface Props {
  sectors: Record<string, TickerNews[]>
  onTickerClick: (ticker: string) => void
}

export function SectorGrid({ sectors, onTickerClick }: Props) {
  const ordered = [
    ...SECTOR_ORDER.filter(s => s in sectors),
    ...Object.keys(sectors).filter(s => !SECTOR_ORDER.includes(s)),
  ]

  return (
    <Tabs defaultValue={ordered[0]} className="w-full">
      {/* Sector tabs with horizontal scroll */}
      <ScrollArea className="w-full border-b border-zinc-800">
        <TabsList className="bg-transparent h-auto px-6 py-0 gap-0 rounded-none">
          {ordered.map(sec => (
            <TabsTrigger
              key={sec}
              value={sec}
              className="rounded-none border-b-2 border-transparent data-[state=active]:border-amber-500 data-[state=active]:text-amber-400 data-[state=active]:bg-transparent text-zinc-500 hover:text-zinc-300 font-mono text-[11px] px-4 py-3"
            >
              {sec}
            </TabsTrigger>
          ))}
        </TabsList>
        <ScrollBar orientation="horizontal" />
      </ScrollArea>

      {/* Sector content */}
      {ordered.map(sec => {
        const stocks = sectors[sec]
        const total = stocks.reduce((n, s) => n + s.news.length, 0)
        return (
          <TabsContent key={sec} value={sec} className="mt-0 px-6 py-4">
            <div className="flex items-center gap-3 mb-4">
              <span className="font-serif italic text-zinc-400 text-sm">{sec}</span>
              <div className="flex-1 h-px bg-zinc-800" />
              <span className="font-mono text-[10px] text-zinc-600">{total} 則</span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {stocks.flatMap(s =>
                s.news.map((item, i) => (
                  <NewsCard
                    key={`${s.ticker}-${i}`}
                    item={item}
                    ticker={s.ticker}
                    onTickerClick={onTickerClick}
                  />
                ))
              )}
            </div>
          </TabsContent>
        )
      })}
    </Tabs>
  )
}
```

- [ ] **Step 3: Commit**

```bash
git add components/stats-bar.tsx components/sector-grid.tsx
git commit -m "feat: add StatsBar and SectorGrid components"
```

---

## Task 9: WatchlistManager Component

**Files:**
- Create: `components/watchlist-manager.tsx`

- [ ] **Step 1: Write the component**

```tsx
// components/watchlist-manager.tsx
'use client'
import { useState } from 'react'
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Settings, X, Plus } from 'lucide-react'
import { WatchlistEntry } from '@/lib/types'

interface Props {
  tickers: WatchlistEntry[]
  onUpdate: (tickers: WatchlistEntry[]) => void
}

export function WatchlistManager({ tickers, onUpdate }: Props) {
  const [symbol, setSymbol] = useState('')
  const [name, setName]     = useState('')
  const [error, setError]   = useState('')

  async function handleAdd() {
    setError('')
    const res = await fetch('/api/watchlist', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ symbol: symbol.toUpperCase(), name: name || symbol }),
    })
    const data = await res.json()
    if (!res.ok) { setError(data.error || 'Error'); return }
    onUpdate(data.tickers)
    setSymbol(''); setName('')
  }

  async function handleRemove(sym: string) {
    const res = await fetch(`/api/watchlist?symbol=${sym}`, { method: 'DELETE' })
    const data = await res.json()
    if (res.ok) onUpdate(data.tickers)
  }

  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon" className="text-zinc-400 hover:text-zinc-200">
          <Settings className="h-4 w-4" />
        </Button>
      </SheetTrigger>
      <SheetContent className="bg-zinc-900 border-zinc-700 text-zinc-100">
        <SheetHeader>
          <SheetTitle className="text-zinc-100">自訂 Watchlist</SheetTitle>
        </SheetHeader>

        {/* Current tickers */}
        <div className="mt-6 space-y-2">
          {tickers.map(t => (
            <div key={t.symbol} className="flex items-center justify-between p-2 bg-zinc-800 rounded">
              <div>
                <span className="font-mono text-sm text-sky-400">{t.symbol}</span>
                <span className="ml-2 text-xs text-zinc-400">{t.name}</span>
              </div>
              <button onClick={() => handleRemove(t.symbol)} className="text-zinc-500 hover:text-rose-400">
                <X className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>

        {/* Add new */}
        <div className="mt-6 space-y-2">
          <p className="text-xs text-zinc-500 uppercase tracking-wide font-mono">新增股票</p>
          <input
            value={symbol} onChange={e => setSymbol(e.target.value)}
            placeholder="代號 (e.g. AAPL)"
            className="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm font-mono text-zinc-200 placeholder:text-zinc-600 focus:outline-none focus:border-amber-500"
          />
          <input
            value={name} onChange={e => setName(e.target.value)}
            placeholder="公司名稱 (選填)"
            className="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-200 placeholder:text-zinc-600 focus:outline-none focus:border-amber-500"
          />
          {error && <p className="text-xs text-rose-400">{error}</p>}
          <Button onClick={handleAdd} className="w-full bg-amber-600 hover:bg-amber-500 text-black font-semibold">
            <Plus className="h-4 w-4 mr-1" /> 新增
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  )
}
```

- [ ] **Step 2: Commit**

```bash
git add components/watchlist-manager.tsx
git commit -m "feat: add WatchlistManager Sheet component"
```

---

## Task 10: Main Page (app/page.tsx) + Layout

**Files:**
- Modify: `app/page.tsx`
- Modify: `app/layout.tsx`

- [ ] **Step 1: Update layout.tsx**

```tsx
// app/layout.tsx
import type { Metadata } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'

const inter = Inter({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'StockWatch v3',
  description: '股市新聞監控儀表板',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-TW" className="dark">
      <head>
        <link
          href="https://fonts.googleapis.com/css2?family=Noto+Serif+TC:wght@400;600;700&family=Playfair+Display:wght@600;700&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className={`${inter.className} bg-zinc-950 text-zinc-100 min-h-screen`}>
        {children}
      </body>
    </html>
  )
}
```

- [ ] **Step 2: Write app/page.tsx**

```tsx
// app/page.tsx
import { getNews } from '@/lib/news'
import { readWatchlist } from '@/lib/watchlist'
import { DashboardClient } from '@/components/dashboard-client'

export const dynamic = 'force-dynamic'  // always SSR, never cache

export default function HomePage() {
  let newsData, watchlist
  try {
    newsData  = getNews()
    watchlist = readWatchlist()
  } catch (e) {
    return (
      <div className="flex items-center justify-center min-h-screen text-zinc-500 font-mono text-sm">
        資料讀取失敗，請確認 daily_log.json 存在
      </div>
    )
  }

  const generatedAt = new Date().toLocaleString('zh-TW')

  return (
    <DashboardClient
      newsData={newsData}
      initialWatchlist={watchlist}
      generatedAt={generatedAt}
    />
  )
}
```

- [ ] **Step 3: Create DashboardClient (handles client-side state)**

```tsx
// components/dashboard-client.tsx
'use client'
import { useState } from 'react'
import { TickerBar } from './ticker-bar'
import { StatsBar } from './stats-bar'
import { SectorGrid } from './sector-grid'
import { WatchlistManager } from './watchlist-manager'
import { ChartDialog } from './chart-dialog'
import { NewsResponse, WatchlistEntry } from '@/lib/types'

interface Props {
  newsData: NewsResponse
  initialWatchlist: WatchlistEntry[]
  generatedAt: string
}

export function DashboardClient({ newsData, initialWatchlist, generatedAt }: Props) {
  const [watchlist, setWatchlist]       = useState(initialWatchlist)
  const [chartTicker, setChartTicker]   = useState<string | null>(null)

  return (
    <div className="min-h-screen bg-zinc-950">
      {/* Sticky ticker tape */}
      <div className="sticky top-0 z-50">
        <TickerBar tickers={watchlist} />
      </div>

      {/* Header */}
      <div className="flex items-center border-b border-zinc-800">
        <div className="flex-1">
          <StatsBar {...newsData.stats} generatedAt={generatedAt} />
        </div>
        <div className="pr-4">
          <WatchlistManager tickers={watchlist} onUpdate={setWatchlist} />
        </div>
      </div>

      {/* Main content */}
      <SectorGrid sectors={newsData.sectors} onTickerClick={setChartTicker} />

      {/* Chart dialog */}
      <ChartDialog
        ticker={chartTicker}
        onClose={() => setChartTicker(null)}
      />
    </div>
  )
}
```

- [ ] **Step 4: Test full page in browser**

```bash
npm run dev
# Open http://localhost:3000
# Expected:
# - TradingView ticker tape at top (live prices)
# - Stats: total news, tickers, bull/bear
# - Sector tabs, news cards with Chinese titles
# - Click ticker badge → TradingView chart dialog opens
# - Settings gear → Watchlist sheet slides in
```

- [ ] **Step 5: Commit**

```bash
git add app/page.tsx app/layout.tsx components/dashboard-client.tsx
git commit -m "feat: wire up main page with all components"
```

---

## Task 11: Build + Deploy

**Files:**
- Create: `ecosystem.config.js`

- [ ] **Step 1: Production build**

```bash
cd /home/ubuntu/projects/stockwatch-ui
npm run build
# Expected: ✓ Compiled successfully
```

- [ ] **Step 2: Create pm2 ecosystem config**

```js
// ecosystem.config.js
module.exports = {
  apps: [{
    name: 'stockwatch-ui',
    script: 'npm',
    args: 'start',
    cwd: '/home/ubuntu/projects/stockwatch-ui',
    env: { PORT: 8083, NODE_ENV: 'production' }
  }]
}
```

- [ ] **Step 3: Start with pm2**

```bash
pm2 start ecosystem.config.js
pm2 save
```

- [ ] **Step 4: Open firewall**

```bash
sudo iptables -I INPUT 7 -p tcp --dport 8083 -j ACCEPT
# Verify
curl http://localhost:8083 | head -5
```

- [ ] **Step 5: Verify in browser**

Open `http://92.5.115.127:8083`

Expected: full dashboard loads with live TradingView ticker tape.

- [ ] **Step 6: Final commit**

```bash
git add ecosystem.config.js
git commit -m "feat: add pm2 ecosystem config for port 8083 deployment"
```

---

## Quick Reference

| Path | What it does |
|---|---|
| `lib/news.ts` | Reads daily_log.json + portfolio.json, returns NewsResponse |
| `lib/watchlist.ts` | CRUD for watchlist.json (lazy ENOENT init) |
| `app/page.tsx` | SSR entry: calls lib directly, renders DashboardClient |
| `app/api/news/route.ts` | Client-callable news endpoint |
| `app/api/watchlist/route.ts` | GET/POST/DELETE watchlist |
| `components/dashboard-client.tsx` | Client shell: manages chart/watchlist state |
| `components/ticker-bar.tsx` | TradingView Ticker Tape (useEffect DOM insert) |
| `components/chart-dialog.tsx` | TradingView Advanced Chart in Dialog |
| `components/news-card.tsx` | Card + Collapsible per news item |
| `components/sector-grid.tsx` | Tabs + ScrollArea + NewsCard grid |
| `components/watchlist-manager.tsx` | Sheet + add/remove UI |
| `components/stats-bar.tsx` | Header stats row |
