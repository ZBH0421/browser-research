"""
診斷腳本 2：查看 chat-message 內部 HTML 結構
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

        await page.goto("https://google.com", timeout=30000)
        await page.wait_for_timeout(1000)
        await context.add_cookies(load_cookies())

        print("建立筆記本...")
        await page.goto("https://notebooklm.google.com", timeout=30000)
        try:
            await page.wait_for_selector(".loading-curtain", state="hidden", timeout=20000)
        except PlaywrightTimeout:
            pass
        await page.wait_for_selector('[aria-label="建立新的筆記本"]', timeout=30000)
        await page.locator('[aria-label="建立新的筆記本"]').click()
        await page.wait_for_timeout(2000)

        await page.wait_for_selector('button:has-text("網站")', timeout=10000)
        await page.locator('button:has-text("網站")').first.click()
        url_area = page.locator('textarea[aria-label="輸入網址"]')
        await url_area.wait_for(timeout=10000)
        await url_area.fill("https://www.sec.gov/Archives/edgar/data/1045810/000104581026000019/q4fy26pr.htm")
        insert_btn = page.locator('button:has-text("插入"):not([disabled])')
        await insert_btn.wait_for(timeout=10000)
        await insert_btn.click()
        await page.wait_for_timeout(10000)

        chat_input = page.locator(
            'textarea[aria-label*="訊息" i], textarea[placeholder*="輸入" i], '
            'div[contenteditable="true"][aria-label*="訊息" i]'
        ).first
        await chat_input.wait_for(timeout=15000)
        await chat_input.fill(PROMPT)
        await page.wait_for_timeout(500)
        await page.locator('[aria-label="提交"]').last.click()

        print("等待回應...")
        await page.wait_for_timeout(5000)
        for i in range(20):
            spinner = await page.locator('mat-progress-spinner, mat-spinner').count()
            if spinner == 0:
                await page.wait_for_timeout(2000)
                if await page.locator('mat-progress-spinner, mat-spinner').count() == 0:
                    break
            await page.wait_for_timeout(2000)
        await page.wait_for_timeout(2000)

        # 取得最後一個 chat-message 的完整 inner HTML
        msg = page.locator("chat-message").last
        html = await msg.inner_html()
        print(f"\n=== 最後 chat-message inner HTML（前 4000 字）===\n{html[:4000]}")

        # 測試 chat-message 內部的子 selector
        sub_selectors = [
            "chat-message .content",
            "chat-message .response-text",
            "chat-message .message-content",
            "chat-message .text",
            "chat-message p",
            "chat-message .body",
            "chat-message [class*='content']",
            "chat-message [class*='text']",
            "chat-message [class*='body']",
            "chat-message response-text",
            "chat-message message-text",
        ]
        print("\n=== chat-message 內部 sub-selector 測試 ===")
        for sel in sub_selectors:
            count = await page.locator(sel).count()
            if count > 0:
                text = (await page.locator(sel).last.inner_text())[:80]
                print(f"  ✅ {sel!r}: {count} 個 → {text!r}")
            else:
                print(f"  ❌ {sel!r}: 0")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
