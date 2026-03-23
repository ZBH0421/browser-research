"""
測試能否用 cookie 登入 NotebookLM（Playwright，ARM64）
"""
import json
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

BASE = Path(__file__).parent
COOKIES_PATH = BASE / "notebooklm_cookies.json"


async def test_login():
    print("=== NotebookLM 登入測試（Playwright）===")

    raw = json.loads(COOKIES_PATH.read_text())
    cookies = []
    for c in raw:
        # sameSite 必須是 "Strict"/"Lax"/"None"，null 要移除
        same_site_map = {
            "no_restriction": "None",
            "lax": "Lax",
            "strict": "Strict",
            None: "Lax",
        }
        cookie = {
            "name": c["name"],
            "value": c["value"],
            "path": c.get("path", "/"),
            "secure": c.get("secure", True),
            "httpOnly": c.get("httpOnly", False),
            "sameSite": same_site_map.get(c.get("sameSite"), "Lax"),
        }
        # hostOnly cookie 用 url 指定，非 hostOnly 用 domain（加點）
        if c.get("hostOnly"):
            cookie["url"] = f"https://{c['domain']}"
            cookie.pop("path", None)  # url 和 path 不能同時存在
        else:
            domain = c["domain"]
            cookie["domain"] = domain if domain.startswith(".") else f".{domain}"
        cookies.append(cookie)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        print("1. 先前往 google.com 建立 context...")
        await page.goto("https://google.com", timeout=30000)
        await page.wait_for_timeout(1000)

        print("2. 植入 cookies...")
        await context.add_cookies(cookies)

        print("3. 前往 notebooklm.google.com...")
        await page.goto("https://notebooklm.google.com", timeout=30000)
        await page.wait_for_timeout(3000)

        current_url = page.url
        title = await page.title()
        print(f"   URL: {current_url}")
        print(f"   Title: {title}")

        if "signin" in current_url or "accounts.google.com" in current_url:
            print("❌ 未登入，被導向登入頁面")
            print("   → cookie 可能已過期，請重新匯出")
        else:
            print("✅ 登入成功！")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(test_login())
