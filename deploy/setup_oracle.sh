#!/bin/bash
# Oracle Cloud VM 部署腳本（Ubuntu 22.04 / 24.04）
# 在 VM 上執行：bash deploy/setup_oracle.sh
#
# 假設目錄結構：
#   ~/projects/browser_research/   ← 本腳本所在
#   ~/projects/stockwatchlist/

set -e

PROJECTS_DIR="$HOME/projects"
MONITOR_DIR="$PROJECTS_DIR/browser_research"
DASHBOARD_DIR="$PROJECTS_DIR/stockwatchlist"

echo "=== Oracle Stock Monitor 部署腳本 ==="
echo "Monitor:   $MONITOR_DIR"
echo "Dashboard: $DASHBOARD_DIR"
echo ""

# ── 1. 系統套件 ────────────────────────────────────────────────────
echo "[1/6] 安裝系統套件..."
sudo apt-get update -qq
sudo apt-get install -y python3-pip python3-venv git curl

# ── 2. Monitor virtualenv ──────────────────────────────────────────
echo "[2/6] 建立 monitor virtualenv..."
cd "$MONITOR_DIR"
python3 -m venv venv
source venv/bin/activate

# PyTorch CPU-only（避免安裝 CUDA 版本，節省空間）
pip install --quiet torch --index-url https://download.pytorch.org/whl/cpu
pip install --quiet -r requirements.txt
python3 -m playwright install chromium --with-deps
deactivate

# ── 3. Dashboard virtualenv ────────────────────────────────────────
echo "[3/6] 建立 dashboard virtualenv..."
cd "$DASHBOARD_DIR"
python3 -m venv venv
source venv/bin/activate
pip install --quiet -r requirements.txt
deactivate

# ── 4. FinBERT 模型預下載（避免首次啟動時卡住）─────────────────────
echo "[4/6] 預下載 FinBERT 模型..."
cd "$MONITOR_DIR"
venv/bin/python3 -c "
from transformers import pipeline
import torch
print('  下載 ProsusAI/finbert (CPU)...')
pipe = pipeline('text-classification', model='ProsusAI/finbert', device='cpu')
result = pipe('AMD stock rises on strong earnings', truncation=True, max_length=512)
print(f'  測試結果：{result[0][\"label\"]} ({result[0][\"score\"]:.2%})')
print('  FinBERT 下載完成')
"

# ── 5. Systemd services ────────────────────────────────────────────
echo "[5/6] 設定 systemd services..."

# Monitor service
sudo tee /etc/systemd/system/stock-monitor.service > /dev/null <<EOF
[Unit]
Description=Stock News Monitor
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$MONITOR_DIR
ExecStart=$MONITOR_DIR/venv/bin/python3 monitor.py
Restart=always
RestartSec=60
StandardOutput=append:$MONITOR_DIR/logs/monitor.log
StandardError=append:$MONITOR_DIR/logs/monitor.log
Environment="PYTHONUNBUFFERED=1"

[Install]
WantedBy=multi-user.target
EOF

# Dashboard service
sudo tee /etc/systemd/system/stock-dashboard.service > /dev/null <<EOF
[Unit]
Description=Stock Watchlist Dashboard
After=network.target stock-monitor.service

[Service]
Type=simple
User=$USER
WorkingDirectory=$DASHBOARD_DIR
ExecStart=$DASHBOARD_DIR/venv/bin/python3 app.py
Restart=always
RestartSec=30
StandardOutput=append:$MONITOR_DIR/logs/dashboard.log
StandardError=append:$MONITOR_DIR/logs/dashboard.log
Environment="PYTHONUNBUFFERED=1"

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable stock-monitor stock-dashboard

# ── 6. Log 目錄 ────────────────────────────────────────────────────
echo "[6/6] 建立 log 目錄..."
mkdir -p "$MONITOR_DIR/logs"

echo ""
echo "=== 部署完成 ==="
echo ""
echo "下一步："
echo ""
echo "1. 填寫 .env："
echo "   nano $MONITOR_DIR/.env"
echo "   （參考 .env.example）"
echo ""
echo "2. 啟動服務："
echo "   sudo systemctl start stock-monitor"
echo "   sudo systemctl start stock-dashboard"
echo ""
echo "3. 查看狀態："
echo "   sudo systemctl status stock-monitor"
echo "   sudo systemctl status stock-dashboard"
echo ""
echo "4. 即時 log："
echo "   tail -f $MONITOR_DIR/logs/monitor.log"
echo "   tail -f $MONITOR_DIR/logs/dashboard.log"
echo ""
echo "5. Oracle 防火牆開放 8050 port（Dashboard）："
echo "   sudo iptables -I INPUT -p tcp --dport 8050 -j ACCEPT"
echo "   sudo iptables -I INPUT -p tcp --dport 8050 -j ACCEPT"
echo "   sudo netfilter-persistent save"
