"""
fetch_filings.py — 從 SEC EDGAR 抓取最新 8-K / 10-Q，解析關鍵段落。

Usage:
    python fetch_filings.py ONDS
    python fetch_filings.py ONDS --forms 8-K
"""
import re
import sys
import json
import asyncio
import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

HEADERS = {"User-Agent": "stock-monitor contact@example.com"}
BASE = Path(__file__).parent
COOKIES_PATH = BASE / "notebooklm_cookies.json"
NOTEBOOK_LOG  = BASE / "notebooklm_notebooks.json"


def _log_notebook(notebook_id: str, source_url: str, ticker: str,
                  form: str, period: str, method: str):
    """記錄每次建立的 NotebookLM 筆記本，供定期審查。"""
    import datetime
    entry = {
        "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "notebook_id": notebook_id,
        "method": method,          # "nlm" 或 "playwright"
        "reason": f"{ticker} {form} {period}",
        "source_url": source_url,
    }
    log = []
    if NOTEBOOK_LOG.exists():
        try:
            log = json.loads(NOTEBOOK_LOG.read_text())
        except Exception:
            log = []
    log.append(entry)
    NOTEBOOK_LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2))

NOTEBOOKLM_PROMPT = (
    "以下是 {ticker} 的 {form}（期間：{period}）財報文件。\n"
    "請用繁體中文撰寫詳細分析（至少 500 字），涵蓋以下四點：\n"
    "1. 主要財務數字：營收、毛利、EPS、現金及負債狀況\n"
    "2. 核心業務表現：各業務線成長動能、市場佔有率變化\n"
    "3. 管理層說明：對本期業績的解讀與關鍵決策\n"
    "4. 未來展望：guidance、風險因素、投資人需關注的重點\n"
    "每點以數字開頭，內容充實具體，避免流於表面。"
)


def _load_notebooklm_cookies() -> list:
    raw = json.loads(COOKIES_PATH.read_text())
    same_site_map = {"no_restriction": "None", "lax": "Lax", "strict": "Strict", None: "Lax"}
    cookies = []
    for c in raw:
        cookie = {
            "name": c["name"], "value": c["value"],
            "secure": c.get("secure", True), "httpOnly": c.get("httpOnly", False),
            "sameSite": same_site_map.get(c.get("sameSite"), "Lax"),
        }
        if c.get("hostOnly"):
            cookie["url"] = f"https://{c['domain']}"
        else:
            domain = c["domain"]
            cookie["domain"] = domain if domain.startswith(".") else f".{domain}"
            cookie["path"] = c.get("path", "/")
        cookies.append(cookie)
    return cookies


async def _analyze_with_notebooklm_async(
    source_url: str, ticker: str, form: str, period: str, timeout: int = 180
) -> str:
    from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout

    prompt = NOTEBOOKLM_PROMPT.format(ticker=ticker, form=form, period=period)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()
        try:
            await page.goto("https://google.com", timeout=30000)
            await page.wait_for_timeout(1000)
            await context.add_cookies(_load_notebooklm_cookies())

            await page.goto("https://notebooklm.google.com", timeout=30000)
            try:
                await page.wait_for_selector(".loading-curtain", state="hidden", timeout=25000)
            except PlaywrightTimeout:
                pass
            await page.wait_for_selector('[aria-label="建立新的筆記本"]', timeout=30000)
            await page.wait_for_timeout(500)
            await page.locator('[aria-label="建立新的筆記本"]').click()
            await page.wait_for_timeout(2000)

            # 取得筆記本 ID（從 URL 解析）並寫入 log
            nb_url = page.url
            nb_id_match = re.search(r"/notebook/([a-f0-9\-]+)", nb_url)
            _log_notebook(
                notebook_id=nb_id_match.group(1) if nb_id_match else nb_url,
                source_url=source_url, ticker=ticker, form=form, period=period,
                method="playwright",
            )

            await page.wait_for_selector('button:has-text("網站")', timeout=10000)
            await page.locator('button:has-text("網站")').first.click()
            url_area = page.locator('textarea[aria-label="輸入網址"]')
            await url_area.wait_for(timeout=10000)
            await url_area.fill(source_url)
            await page.wait_for_timeout(500)
            insert_btn = page.locator('button:has-text("插入"):not([disabled])')
            await insert_btn.wait_for(timeout=10000)
            await insert_btn.click()

            # 等待來源處理完成
            start = asyncio.get_event_loop().time()
            ready = False
            while asyncio.get_event_loop().time() - start < timeout:
                for sel in ['source-item', '[data-source-id]', '.source-item', 'mat-list-item']:
                    if await page.locator(sel).count() > 0:
                        ready = True
                        break
                if ready:
                    break
                spinner = await page.locator('mat-progress-spinner, mat-spinner').count()
                if spinner == 0:
                    await page.wait_for_timeout(2000)
                    if await page.locator('mat-progress-spinner, mat-spinner').count() == 0:
                        ready = True
                        break
                await page.wait_for_timeout(3000)
            if not ready:
                raise TimeoutError(f"NotebookLM 來源處理超時（{timeout}s）")
            await page.wait_for_timeout(2000)

            chat_input = page.locator(
                'textarea[aria-label*="訊息" i], '
                'textarea[placeholder*="輸入" i], '
                'div[contenteditable="true"][aria-label*="訊息" i]'
            ).first
            await chat_input.wait_for(timeout=10000)
            await chat_input.fill(prompt)
            await page.wait_for_timeout(500)
            await page.locator('[aria-label="提交"]').last.click()

            await page.wait_for_timeout(5000)
            start = asyncio.get_event_loop().time()
            while asyncio.get_event_loop().time() - start < timeout:
                spinner = await page.locator(
                    'mat-progress-spinner, mat-spinner, [class*="loading"]'
                ).count()
                if spinner == 0:
                    break
                await page.wait_for_timeout(3000)
            await page.wait_for_timeout(2000)

            msg_contents = await page.locator("chat-message .message-content").all()
            if not msg_contents:
                raise RuntimeError("無法取得 NotebookLM 回應")
            response_text = (await msg_contents[-1].inner_text()).strip()
            # 清除引用標號
            response_text = re.sub(r"\n\d+\n", "", response_text)
            response_text = re.sub(r"\d+\n", "", response_text)
            response_text = re.sub(r"\n\.\.\.\n", "", response_text)
            return response_text.strip()
        finally:
            await browser.close()


def analyze_filing_notebooklm(source_url: str, ticker: str, form: str, period: str) -> str:
    """同步包裝，供 monitor.py 呼叫。Cookie 失效或任何錯誤時拋出例外。"""
    if not COOKIES_PATH.exists():
        raise FileNotFoundError("notebooklm_cookies.json 不存在")
    return asyncio.run(_analyze_with_notebooklm_async(source_url, ticker, form, period))


def analyze_filing_nlm(source_url: str, ticker: str, form: str, period: str,
                       source_wait: int = 15) -> str:
    """用 nlm CLI 分析 SEC filing。比 Playwright 版更穩定（走 API 非 UI）。
    需要 nlm 已安裝且認證有效（~/.local/bin/nlm）。
    """
    import subprocess
    import shutil

    nlm = shutil.which("nlm") or str(Path.home() / ".local/bin/nlm")
    if not Path(nlm).exists():
        raise FileNotFoundError("找不到 nlm 指令，請先執行：uv tool install notebooklm-mcp-cli")

    def run(args: list[str]) -> str:
        result = subprocess.run(
            [nlm] + args, capture_output=True, text=True, timeout=60
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip())
        return result.stdout.strip()

    # 1. 建立筆記本
    out = run(["notebook", "create", f"{ticker} {form} {period}"])
    nb_id = None
    for line in out.splitlines():
        if line.strip().startswith("ID:"):
            nb_id = line.strip().removeprefix("ID:").strip()
            break
    if not nb_id:
        raise RuntimeError(f"無法解析筆記本 ID，輸出：{out}")

    _log_notebook(nb_id, source_url, ticker, form, period, method="nlm")

    try:
        # 2. 加入來源
        run(["source", "add", nb_id, "--url", source_url])

        # 3. 等待來源處理
        import time
        time.sleep(source_wait)

        # 4. 發送分析 prompt
        prompt = (
            f"以下是 {ticker} 的 {form}（期間：{period}）財報文件。\n"
            "請用繁體中文撰寫詳細分析（至少 500 字），涵蓋以下四點：\n"
            "1. 主要財務數字：營收、毛利、EPS、現金及負債狀況\n"
            "2. 核心業務表現：各業務線成長動能、市場佔有率變化\n"
            "3. 管理層說明：對本期業績的解讀與關鍵決策\n"
            "4. 未來展望：guidance、風險因素、投資人需關注的重點\n"
            "每點以數字開頭，內容充實具體，避免流於表面。"
        )
        result = subprocess.run(
            [nlm, "notebook", "query", nb_id, prompt, "--timeout", "180"],
            capture_output=True, text=True, timeout=200
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip())

        import json as _json
        data = _json.loads(result.stdout)
        answer = data["value"]["answer"]

        # 清除引用標號（[1], [2] 格式）
        answer = re.sub(r"\s*\[\d+\]", "", answer)
        return answer.strip()

    except Exception:
        raise


EDGAR_BASE = "https://www.sec.gov"


_TICKER_CIK_CACHE: dict[str, str] = {}
_TICKER_NAME_CACHE: dict[str, str] = {}

def get_cik(ticker: str, verbose: bool = False) -> str | None:
    """ticker → CIK（用 SEC 官方 ticker 對照表，精確匹配）"""
    ticker = ticker.upper()
    if ticker in _TICKER_CIK_CACHE:
        return _TICKER_CIK_CACHE[ticker]
    url = "https://www.sec.gov/files/company_tickers.json"
    r = requests.get(url, headers=HEADERS, timeout=10)
    for entry in r.json().values():
        if entry.get("ticker", "").upper() == ticker:
            cik = str(entry["cik_str"])
            name = entry.get("title", "")
            _TICKER_CIK_CACHE[ticker] = cik
            _TICKER_NAME_CACHE[ticker] = name
            if verbose:
                print(f"  [filings] {ticker} → CIK {cik} ({name})")
            return cik
    return None


def _parse_entry(entry, ns: dict, filings: list):
    title = entry.findtext("atom:title", "", ns)
    updated = entry.findtext("atom:updated", "", ns)[:10]
    link = entry.find("atom:link", ns)
    href = link.get("href", "") if link is not None else ""
    acc = re.search(r"(\d{18})", href.replace("-", ""))
    accession = acc.group(1) if acc else href
    form = title.split(" ")[0] if title else "UNKNOWN"
    filings.append({"form": form, "date": updated,
                    "accession": accession, "index_url": href})


def _fetch_rss_for_form(cik: str, form: str) -> list[dict]:
    """單一 form type 的 RSS 查詢（EDGAR 不支援逗號分隔）"""
    url = (
        f"{EDGAR_BASE}/cgi-bin/browse-edgar"
        f"?action=getcompany&CIK={cik}&type={form.strip()}"
        f"&dateb=&owner=include&count=10&output=atom"
    )
    r = requests.get(url, headers=HEADERS, timeout=10)
    root = ET.fromstring(r.content)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    filings = []
    for entry in root.findall("atom:entry", ns):
        _parse_entry(entry, ns, filings)
    return filings


def get_rss_filings(cik: str, forms: str = "8-K,10-Q,10-K") -> list[dict]:
    """取得該公司最新 filings RSS，回傳 list of {form, date, accession, index_url}
    EDGAR RSS 不支援逗號分隔 type，分別查詢後合併。
    """
    form_list = [f.strip() for f in forms.split(",")]
    all_filings: list[dict] = []
    seen_acc: set[str] = set()
    for form in form_list:
        for f in _fetch_rss_for_form(cik, form):
            if f["accession"] not in seen_acc:
                all_filings.append(f)
                seen_acc.add(f["accession"])
    return all_filings




def resolve_doc_url(index_url: str) -> str | None:
    """從 filing index 頁面找到主要文件的直接 URL。
    優先抓 EX-99.1（8-K earnings release），其次抓主文件。
    """
    r = requests.get(index_url, headers=HEADERS, timeout=15)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    ex991_url = None
    main_url = None
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/ix?doc="):
            href = href[len("/ix?doc="):]
        if not href.startswith("/Archives/edgar/data/"):
            continue
        if not href.endswith((".htm", ".html")):
            continue
        fname = href.split("/")[-1].lower()
        if "ex99" in fname or "ex-99" in fname or "pressrelease" in fname or "earnings" in fname:
            ex991_url = EDGAR_BASE + href
        elif main_url is None and "ex" not in fname:
            main_url = EDGAR_BASE + href

    return ex991_url or main_url


def fetch_filing_text(index_url: str) -> str:
    """從 filing index 頁面找到主要 HTM 文件並抓取文字。"""
    doc_url = resolve_doc_url(index_url)

    if not doc_url:
        return ""

    r2 = requests.get(doc_url, headers=HEADERS, timeout=30)
    r2.raise_for_status()
    soup2 = BeautifulSoup(r2.text, "html.parser")
    return soup2.get_text(separator="\n", strip=True)


def extract_key_sections(text: str) -> str:
    """從完整財報文字中提取關鍵段落（無字數上限）。"""
    lines = text.splitlines()
    sections = []

    def find_item(item_prefix: str, max_lines: int = 600) -> str:
        """找第一個以 'Item X.' 開頭的標題行（長度 < 120 表示是標題而非內文）。"""
        for i, line in enumerate(lines):
            stripped = line.strip().lower()
            if stripped.startswith(item_prefix) and len(stripped) < 120:
                return "\n".join(lines[i: i + max_lines])
        return ""

    def find_keyword_section(keywords: list[str], max_lines: int = 300,
                             min_line: int = 0) -> str:
        for i, line in enumerate(lines):
            if i < min_line:
                continue
            if any(kw.lower() in line.lower() for kw in keywords):
                return "\n".join(lines[i: i + max_lines])
        return ""

    # MD&A: Item 7 (10-K) first, fall back to Item 2 (10-Q)
    mda = find_item("item 7.", 600) or find_item("item 2 management", 600)
    if not mda:
        mda = find_keyword_section(
            ["management\u2019s discussion", "management's discussion"],
            max_lines=600, min_line=len(lines) // 4)
    if mda:
        sections.append("=== MD&A ===\n" + mda)

    # Financial Statements: Item 8 (10-K) first, fall back to Item 1 (10-Q)
    fin = find_item("item 8.", 500) or find_item("item 1 financial", 500)
    if not fin:
        fin = find_keyword_section(
            ["consolidated statement", "consolidated balance sheet",
             "statements of operations"],
            max_lines=500, min_line=len(lines) // 4)
    if fin:
        sections.append("=== FINANCIAL STATEMENTS ===\n" + fin)

    return "\n\n".join(sections)


def analyze_filing(ticker: str, form: str, period: str, text: str) -> str:
    """用 Groq 分析財報關鍵段落，回傳繁體中文摘要。"""
    import os
    from groq import Groq

    client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    model = os.getenv("GROQ_MODEL", "qwen/qwen3-32b")

    prompt = (
        f"以下是 {ticker} 的 {form}（期間：{period}）關鍵段落：\n\n"
        f"{text[:16000]}\n\n"
        f"請用繁體中文撰寫詳細分析（至少 500 字），涵蓋以下四點：\n"
        f"1. 主要財務數字：營收、毛利、EPS、現金及負債狀況\n"
        f"2. 核心業務表現：各業務線成長動能、市場佔有率變化\n"
        f"3. 管理層說明：對本期業績的解讀與關鍵決策\n"
        f"4. 未來展望：guidance、風險因素、投資人需關注的重點\n"
        f"每點以數字開頭，內容充實具體，避免流於表面。"
    )

    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=2500,
    )
    text = resp.choices[0].message.content.strip()
    text = re.sub(r"<think>.*?</think>\s*", "", text, flags=re.DOTALL)
    text = re.sub(r"<think>.*$", "", text, flags=re.DOTALL)
    # Strip Markdown formatting (Telegram plain text doesn't render it)
    text = re.sub(r"#{1,6}\s*", "", text)
    text = re.sub(r"\*{1,3}(.+?)\*{1,3}", r"\1", text)
    return text.strip()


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
