"""
test_curl_cffi.py — 測試 curl_cffi 能否抓到被 requests 擋住的文章內容

用法:
    python test_curl_cffi.py <url1> [url2] ...

範例:
    python test_curl_cffi.py https://www.reuters.com/... https://www.cnbc.com/...
"""
import sys
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
import requests as std_requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
PAYWALL_MIN_CHARS = 200


def extract_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "aside", "header"]):
        tag.decompose()
    article = soup.find("article") or soup.find("main") or soup.body
    if not article:
        return ""
    return " ".join(article.get_text(separator="\n").split())


def test_std_requests(url: str) -> tuple[int, str]:
    try:
        resp = std_requests.get(url, headers=HEADERS, timeout=15)
        text = extract_text(resp.text)
        return resp.status_code, text
    except Exception as e:
        return 0, f"[ERROR] {e}"


def test_curl_cffi(url: str) -> tuple[int, str]:
    try:
        resp = cffi_requests.get(url, headers=HEADERS, impersonate="chrome120", timeout=15)
        text = extract_text(resp.text)
        return resp.status_code, text
    except Exception as e:
        return 0, f"[ERROR] {e}"


def summarize(text: str, max_chars: int = 300) -> str:
    if not text or text.startswith("[ERROR]"):
        return text or "[empty]"
    if len(text) < PAYWALL_MIN_CHARS:
        return f"[可能被擋/paywall — 只有 {len(text)} 字元] {text[:100]}"
    return text[:max_chars] + ("..." if len(text) > max_chars else "")


def run(urls: list[str]):
    for url in urls:
        print(f"\n{'='*70}")
        print(f"URL: {url}")
        print(f"{'='*70}")

        code1, text1 = test_std_requests(url)
        ok1 = len(text1) >= PAYWALL_MIN_CHARS and not text1.startswith("[ERROR]")
        print(f"\n[std requests]  HTTP {code1}  |  {len(text1)} 字元  |  {'✅ OK' if ok1 else '❌ 失敗'}")
        print(f"  {summarize(text1)}")

        code2, text2 = test_curl_cffi(url)
        ok2 = len(text2) >= PAYWALL_MIN_CHARS and not text2.startswith("[ERROR]")
        print(f"\n[curl_cffi]     HTTP {code2}  |  {len(text2)} 字元  |  {'✅ OK' if ok2 else '❌ 失敗'}")
        print(f"  {summarize(text2)}")

        if not ok1 and ok2:
            print("\n  → curl_cffi 改善了抓取結果 🎉")
        elif ok1 and ok2:
            print("\n  → 兩者都可以抓到")
        elif not ok1 and not ok2:
            print("\n  → 兩者都失敗（可能是 paywall 或需要 Playwright）")


if __name__ == "__main__":
    urls = sys.argv[1:]
    if not urls:
        print("用法: python test_curl_cffi.py <url1> [url2] ...")
        sys.exit(1)
    run(urls)
