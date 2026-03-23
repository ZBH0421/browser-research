"""
探索 NotebookLM UI — 找到 URL 輸入框
"""
import json
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

BASE = Path(__file__).parent
COOKIES_PATH = BASE / "notebooklm_cookies.json"
OUT = BASE / "output"
OUT.mkdir(exist_ok=True)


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


async def explore():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()

        # 登入
        await page.goto("https://google.com", timeout=30000)
        await page.wait_for_timeout(1000)
        await context.add_cookies(load_cookies())

        # Step 1: 建立新筆記本
        print("=== Step 1: 建立新筆記本 ===")
        await page.goto("https://notebooklm.google.com", timeout=30000)
        try:
            await page.wait_for_selector(".loading-curtain", state="hidden", timeout=20000)
        except Exception:
            pass
        # 等待「建立新的筆記本」按鈕出現
        await page.wait_for_selector('[aria-label="建立新的筆記本"]', timeout=15000)
        await page.wait_for_timeout(500)
        await page.locator('[aria-label="建立新的筆記本"]').click()
        await page.wait_for_timeout(3000)
        print(f"  URL: {page.url}")

        # 截圖確認 source selection dialog 存在
        await page.screenshot(path=str(OUT / "step2_source_panel.png"))

        # 找「網站」按鈕
        website_btn = page.locator('button:has-text("網站")')
        count = await website_btn.count()
        print(f"  網站按鈕數量: {count}")
        if count == 0:
            print("  ❌ 找不到網站按鈕")
            # 印出所有按鈕
            for b in await page.locator("button").all():
                txt = (await b.inner_text()).strip().replace("\n", " ")
                print(f"    btn: {repr(txt[:80])}")
            await browser.close()
            return

        # Step 2: 點擊「網站」並等待 URL 輸入對話框
        print("\n=== Step 2: 點擊「網站」===")
        await website_btn.first.click()

        # 等待 URL 輸入出現（最多 5 秒）
        print("  等待 URL 輸入框...")
        for selector in [
            'input[type="url"]',
            'input[placeholder*="http"]',
            'input[placeholder*="URL"]',
            'input[placeholder*="網址"]',
            'input[placeholder*="url"]',
            'mat-dialog-container input',
            'dialog input',
            '.cdk-overlay-container input',
        ]:
            try:
                await page.wait_for_selector(selector, timeout=3000)
                print(f"  ✅ 找到 URL 輸入: {selector}")
                break
            except Exception:
                pass

        await page.wait_for_timeout(1000)
        await page.screenshot(path=str(OUT / "step3_after_website_click.png"))

        # 列出所有 input
        inputs = await page.locator("input").all()
        print(f"  inputs: {len(inputs)}")
        for inp in inputs:
            placeholder = await inp.get_attribute("placeholder") or ""
            type_ = await inp.get_attribute("type") or ""
            cls = await inp.get_attribute("class") or ""
            print(f"    input type={repr(type_)} placeholder={repr(placeholder)} class={repr(cls[:60])}")

        # 列出所有可見 buttons
        buttons = await page.locator("button").all()
        visible_btns = []
        for b in buttons:
            try:
                if await b.is_visible():
                    txt = (await b.inner_text()).strip().replace("\n", " ")
                    aria = await b.get_attribute("aria-label") or ""
                    if txt or aria:
                        visible_btns.append(f"text={repr(txt[:50])} aria={repr(aria[:50])}")
            except Exception:
                pass
        print(f"  visible buttons: {len(visible_btns)}")
        for v in visible_btns:
            print(f"    {v}")

        # 儲存 overlay container HTML（dialog 通常在這裡）
        overlay = await page.locator(".cdk-overlay-container").inner_html()
        (OUT / "step3_overlay.html").write_text(overlay[:50000])
        print("  overlay HTML 已儲存")

        await browser.close()
        print("\n完成")


if __name__ == "__main__":
    asyncio.run(explore())
