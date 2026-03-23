"""
診斷腳本：查看 NotebookLM 聊天回應的 DOM 結構
"""
import json
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout

BASE = Path(__file__).parent
COOKIES_PATH = BASE / "notebooklm_cookies.json"

PROMPT = "請用一句話說明 NVIDIA 是什麼公司。"

def load_cookies():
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


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()

        # 登入
        await page.goto("https://google.com", timeout=30000)
        await page.wait_for_timeout(1000)
        await context.add_cookies(load_cookies())

        # 建立新筆記本（加入 SEC 文件作為來源）
        print("建立筆記本...")
        await page.goto("https://notebooklm.google.com", timeout=30000)
        try:
            await page.wait_for_selector(".loading-curtain", state="hidden", timeout=20000)
        except PlaywrightTimeout:
            pass
        await page.wait_for_selector('[aria-label="建立新的筆記本"]', timeout=30000)
        await page.locator('[aria-label="建立新的筆記本"]').click()
        await page.wait_for_timeout(2000)

        # 加入 URL 來源
        await page.wait_for_selector('button:has-text("網站")', timeout=10000)
        await page.locator('button:has-text("網站")').first.click()
        url_area = page.locator('textarea[aria-label="輸入網址"]')
        await url_area.wait_for(timeout=10000)
        await url_area.fill("https://www.sec.gov/Archives/edgar/data/1045810/000104581026000019/q4fy26pr.htm")
        insert_btn = page.locator('button:has-text("插入"):not([disabled])')
        await insert_btn.wait_for(timeout=10000)
        await insert_btn.click()
        await page.wait_for_timeout(10000)
        print("來源已加入")

        # 發送短 prompt
        print("發送 prompt...")
        chat_input = page.locator(
            'textarea[aria-label*="訊息" i], '
            'textarea[placeholder*="輸入" i], '
            'div[contenteditable="true"][aria-label*="訊息" i], '
            'div[contenteditable="true"][placeholder*="輸入" i]'
        ).first
        await chat_input.wait_for(timeout=15000)
        await chat_input.fill(PROMPT)
        await page.wait_for_timeout(500)
        submit_btn = page.locator('[aria-label="提交"]').last
        await submit_btn.click()

        # 等待回應
        print("等待回應...")
        await page.wait_for_timeout(5000)
        for i in range(20):
            spinner = await page.locator('mat-progress-spinner, mat-spinner').count()
            if spinner == 0:
                await page.wait_for_timeout(2000)
                spinner2 = await page.locator('mat-progress-spinner, mat-spinner').count()
                if spinner2 == 0:
                    break
            await page.wait_for_timeout(2000)
            print(f"  等待... {i*2+5}s")

        await page.wait_for_timeout(2000)

        # 截圖
        output_dir = BASE / "output"
        output_dir.mkdir(exist_ok=True)
        await page.screenshot(path=str(output_dir / "dom_inspect.png"), full_page=True)
        print("截圖已儲存")

        # 嘗試各種 selector，印出命中數量和文字
        selectors_to_test = [
            "response-view",
            "chat-turn",
            "chat-message",
            "[class*='response']",
            "[class*='chat-turn']",
            "[class*='message']",
            "model-response",
            "[data-role='model']",
            "[data-message-author-role]",
            "response-container",
            ".response",
            "div.response",
            "markdown-viewer",
            "[class*='markdown']",
            "formatted-text",
        ]

        print("\n=== Selector 測試 ===")
        for sel in selectors_to_test:
            count = await page.locator(sel).count()
            if count > 0:
                text = (await page.locator(sel).last.inner_text())[:100]
                print(f"  ✅ {sel!r}: {count} 個 → {text!r}")
            else:
                print(f"  ❌ {sel!r}: 0")

        # 取得聊天區域的 outer HTML（只取前 3000 字）
        print("\n=== 聊天區域 HTML 結構（部分）===")
        chat_html = await page.locator(".chat-panel, section[class*='chat'], [class*='conversation']").first.inner_html()
        print(chat_html[:3000])

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
