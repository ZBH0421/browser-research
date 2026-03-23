"""
NotebookLM 完整流程測試：
1. 建立新筆記本
2. 加入 SEC filing URL
3. 等待來源處理完成
4. 發送財報分析 prompt
5. 取得並回傳分析結果
"""
import json
import asyncio
import re
from pathlib import Path
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout

BASE = Path(__file__).parent
COOKIES_PATH = BASE / "notebooklm_cookies.json"

PROMPT_TEMPLATE = (
    "以下是 {ticker} 的 {form}（期間：{period}）財報文件。\n"
    "請用繁體中文撰寫詳細分析（至少 500 字），涵蓋以下四點：\n"
    "1. 主要財務數字：營收、毛利、EPS、現金及負債狀況\n"
    "2. 核心業務表現：各業務線成長動能、市場佔有率變化\n"
    "3. 管理層說明：對本期業績的解讀與關鍵決策\n"
    "4. 未來展望：guidance、風險因素、投資人需關注的重點\n"
    "每點以數字開頭，內容充實具體，避免流於表面。"
)


def load_cookies():
    raw = json.loads(COOKIES_PATH.read_text())
    same_site_map = {
        "no_restriction": "None", "lax": "Lax", "strict": "Strict", None: "Lax",
    }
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


async def analyze_with_notebooklm(
    source_url: str,
    ticker: str,
    form: str,
    period: str,
    *,
    headless: bool = True,
    timeout: int = 180,
) -> str:
    """
    用 NotebookLM 分析 SEC filing。
    回傳分析文字，或失敗時拋出例外。
    """
    prompt = PROMPT_TEMPLATE.format(ticker=ticker, form=form, period=period)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()

        try:
            # ── 登入 ────────────────────────────────────────────────
            await page.goto("https://google.com", timeout=30000)
            await page.wait_for_timeout(1000)
            await context.add_cookies(load_cookies())

            # ── 建立新筆記本 ─────────────────────────────────────────
            print("[1/5] 建立新筆記本...")
            await page.goto("https://notebooklm.google.com", timeout=30000)
            try:
                await page.wait_for_selector(".loading-curtain", state="hidden", timeout=25000)
            except PlaywrightTimeout:
                pass
            try:
                await page.wait_for_selector('[aria-label="建立新的筆記本"]', timeout=30000)
            except PlaywrightTimeout:
                await page.screenshot(path=str(BASE / "output" / "debug_home.png"))
                print(f"   當前 URL: {page.url}")
                raise
            await page.wait_for_timeout(500)
            await page.locator('[aria-label="建立新的筆記本"]').click()
            await page.wait_for_timeout(2000)
            notebook_url = page.url
            print(f"   筆記本 URL: {notebook_url}")

            # ── 點擊「網站」來源 ──────────────────────────────────────
            print("[2/5] 開啟網站來源對話框...")
            await page.wait_for_selector('button:has-text("網站")', timeout=10000)
            await page.locator('button:has-text("網站")').first.click()

            # ── 輸入 URL ─────────────────────────────────────────────
            print(f"[3/5] 輸入 URL: {source_url}")
            url_area = page.locator('textarea[aria-label="輸入網址"]')
            await url_area.wait_for(timeout=10000)
            await url_area.fill(source_url)
            await page.wait_for_timeout(500)

            # 點擊「插入」（等待按鈕可點擊）
            insert_btn = page.locator('button:has-text("插入"):not([disabled])')
            await insert_btn.wait_for(timeout=10000)
            await insert_btn.click()
            print("   已送出 URL")

            # ── 等待來源處理完成 ──────────────────────────────────────
            print("[4/5] 等待來源處理完成...")
            # 等待 loading 消失或來源卡片出現
            source_ready_selectors = [
                'source-item',
                '[data-source-id]',
                '.source-item',
                'mat-list-item',
            ]
            start = asyncio.get_event_loop().time()
            ready = False
            while asyncio.get_event_loop().time() - start < timeout:
                for sel in source_ready_selectors:
                    count = await page.locator(sel).count()
                    if count > 0:
                        ready = True
                        break
                if ready:
                    break
                # 也檢查 spinner 是否消失
                spinner = await page.locator('mat-progress-spinner, mat-spinner').count()
                if spinner == 0:
                    # 再等 2 秒確認
                    await page.wait_for_timeout(2000)
                    spinner2 = await page.locator('mat-progress-spinner, mat-spinner').count()
                    if spinner2 == 0:
                        ready = True
                        break
                await page.wait_for_timeout(3000)
                elapsed = int(asyncio.get_event_loop().time() - start)
                print(f"   等待中... {elapsed}s")

            if not ready:
                raise TimeoutError(f"來源處理超時（{timeout}s）")
            await page.wait_for_timeout(2000)
            print("   來源已就緒")

            # ── 發送 prompt ───────────────────────────────────────────
            print("[5/5] 發送分析 prompt...")
            # 找聊天輸入框（textarea 或 div[contenteditable]）
            chat_input = page.locator(
                'textarea[aria-label*="訊息" i], '
                'textarea[placeholder*="輸入" i], '
                'div[contenteditable="true"][aria-label*="訊息" i], '
                'div[contenteditable="true"][placeholder*="輸入" i]'
            ).first
            await chat_input.wait_for(timeout=10000)
            await chat_input.fill(prompt)
            await page.wait_for_timeout(500)

            # 送出（Enter 或點擊送出按鈕）
            submit_btn = page.locator('[aria-label="提交"]').last
            await submit_btn.click()

            # 等待回應
            print("   等待 NotebookLM 回應...")
            await page.wait_for_timeout(5000)

            # 等待回應完成（spinner 消失）
            start = asyncio.get_event_loop().time()
            while asyncio.get_event_loop().time() - start < timeout:
                spinner = await page.locator(
                    'mat-progress-spinner, mat-spinner, [class*="loading"]'
                ).count()
                if spinner == 0:
                    break
                await page.wait_for_timeout(3000)
                elapsed = int(asyncio.get_event_loop().time() - start)
                print(f"   回應生成中... {elapsed}s")

            await page.wait_for_timeout(2000)

            # 取得最後一個 AI 回應（使用正確 selector，排除 UI 按鈕）
            response_text = ""
            msg_contents = await page.locator("chat-message .message-content").all()
            if msg_contents:
                response_text = (await msg_contents[-1].inner_text()).strip()

            if not response_text:
                # fallback: 截圖供除錯
                await page.screenshot(
                    path=str(BASE / "output" / "notebooklm_response.png")
                )

            # 清除引用標號（\n1\n 或句末的數字\n）
            response_text = re.sub(r"\n\d+\n", "", response_text)
            response_text = re.sub(r"\d+\n", "", response_text)
            response_text = re.sub(r"\n\.\.\.\n", "", response_text)

            return response_text.strip()

        finally:
            await browser.close()


async def main():
    """測試：NVDA 最近一份 8-K"""
    from notify import send_telegram, format_filing_line

    # NVDA 最新 8-K（FY26 Q4 財報新聞稿）
    source_url = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000019/q4fy26pr.htm"
    ticker = "NVDA"
    form = "8-K"
    period = "2026-02-25"

    print(f"測試 NotebookLM 分析：{ticker} {form} ({period})")
    print(f"來源 URL: {source_url}")
    print("=" * 60)

    try:
        result = await analyze_with_notebooklm(source_url, ticker, form, period)
        print("\n=== 分析結果 ===")
        print(result[:3000])
        print(f"\n（共 {len(result)} 字）")

        # 發送 Telegram
        print("\n發送至 Telegram...")
        header = f"[財報 NotebookLM] {ticker} {form} ({period})\n{'='*40}\n"
        ok = send_telegram(header + result)
        print("✅ Telegram 已送出" if ok else "❌ Telegram 發送失敗")
    except Exception as e:
        print(f"\n❌ 失敗: {e}")
        raise


if __name__ == "__main__":
    asyncio.run(main())
