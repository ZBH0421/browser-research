"""
login_notebooklm.py — 在 VM 上手動登入 Google，自動儲存 cookie。

用法：
    python3 login_notebooklm.py

流程：
    1. 開啟虛擬螢幕 (Xvfb) + 有頭 Chromium
    2. 每 5 秒截一張圖到 /tmp/login_screen.png，你可以用 scp 看進度
    3. 登入完成後按 Enter，自動存 cookie 到 notebooklm_cookies.json
"""
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

COOKIES_PATH = Path(__file__).parent / "notebooklm_cookies.json"
SCREENSHOT_PATH = Path("/tmp/login_screen.png")
DISPLAY = ":99"


def start_xvfb():
    proc = subprocess.Popen(
        ["Xvfb", DISPLAY, "-screen", "0", "1440x900x24"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1)
    return proc


async def run_login():
    from playwright.async_api import async_playwright

    import os
    os.environ["DISPLAY"] = DISPLAY

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
            env={**dict(__import__("os").environ), "DISPLAY": DISPLAY},
        )
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()

        print("開啟 NotebookLM...")
        await page.goto("https://notebooklm.google.com", timeout=30000)

        print()
        print("請用另一個終端機執行以下指令，每 5 秒看一次畫面：")
        print()
        print(f"  watch -n 5 'scp ubuntu@<你的VM IP>:{SCREENSHOT_PATH} ~/Desktop/login_screen.png'")
        print()
        print("或直接 scp 一次：")
        print(f"  scp ubuntu@<你的VM IP>:{SCREENSHOT_PATH} ~/Desktop/login_screen.png")
        print()
        print("在 Chromium 裡完成 Google 登入後，回到這裡按 Enter...")

        # 持續截圖
        stop_flag = {"stop": False}

        async def take_screenshots():
            while not stop_flag["stop"]:
                try:
                    await page.screenshot(path=str(SCREENSHOT_PATH))
                except Exception:
                    pass
                await asyncio.sleep(5)

        screenshot_task = asyncio.create_task(take_screenshots())

        # 等待使用者確認登入完成
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, input)

        stop_flag["stop"] = True
        await screenshot_task

        # 確認是否登入成功
        await page.goto("https://notebooklm.google.com", timeout=30000)
        await page.wait_for_timeout(3000)

        if "accounts.google.com" in page.url:
            print("❌ 偵測到還在登入頁，請重試")
            await browser.close()
            return

        # 儲存 cookie
        cookies = await context.cookies([
            "https://google.com",
            "https://notebooklm.google.com",
        ])
        COOKIES_PATH.write_text(json.dumps(cookies, ensure_ascii=False, indent=2))
        print(f"✅ 已儲存 {len(cookies)} 個 cookie 到 {COOKIES_PATH}")

        await browser.close()


def main():
    print("啟動 Xvfb 虛擬螢幕...")
    xvfb = start_xvfb()
    try:
        asyncio.run(run_login())
    finally:
        xvfb.terminate()
        print("Xvfb 已關閉")


if __name__ == "__main__":
    main()
