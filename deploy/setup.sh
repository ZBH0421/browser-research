#!/bin/bash
# Google Cloud e2-micro 部署腳本
# 在 VM 上執行：bash deploy/setup.sh

set -e

echo "=== Stock Monitor 部署腳本 ==="

# 安裝系統依賴
sudo apt-get update -qq
sudo apt-get install -y python3-pip python3-venv git

# 建立虛擬環境（browser_research）
cd ~/browser_research
python3 -m venv venv
source venv/bin/activate
pip install --quiet requests beautifulsoup4 feedparser groq python-dotenv playwright
python3 -m playwright install chromium --with-deps

# 建立虛擬環境（stock_watchlist）
cd ~/stock_watchlist
python3 -m venv venv
source venv/bin/activate
pip install --quiet -r requirements.txt

# 建立 logs 目錄
mkdir -p ~/browser_research/logs

# 設定 crontab（每天 00:00 UTC = 台灣 08:00 寄 Email）
CRON_JOB="0 0 * * * cd ~/browser_research && venv/bin/python3 daily_digest.py >> logs/digest.log 2>&1"
(crontab -l 2>/dev/null | grep -v "daily_digest"; echo "$CRON_JOB") | crontab -

echo ""
echo "=== 部署完成 ==="
echo ""
echo "下一步："
echo "1. 填寫 .env 檔案："
echo "   nano ~/browser_research/.env"
echo ""
echo "2. 啟動監控（背景執行）："
echo "   cd ~/browser_research"
echo "   nohup venv/bin/python3 monitor.py >> logs/monitor.log 2>&1 &"
echo ""
echo "3. 啟動 Dash 儀表板（背景執行，對外開放 8050 port）："
echo "   cd ~/stock_watchlist"
echo "   nohup venv/bin/python3 app.py >> ~/browser_research/logs/dashboard.log 2>&1 &"
echo ""
echo "4. 查看監控 log："
echo "   tail -f ~/browser_research/logs/monitor.log"
