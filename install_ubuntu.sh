#!/bin/bash
set -e
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_NAME="financeflow"
APP_PORT=5001
CURRENT_USER=$(whoami)

echo "====================================================="
echo "  FinanceFlow — Ubuntu Installer"
echo "====================================================="

echo "[1/5] Installing system packages..."
sudo apt-get update -qq
sudo apt-get install -y python3 python3-pip python3-venv tesseract-ocr tesseract-ocr-eng poppler-utils -qq
echo "  ✓ Done"

echo "[2/5] Setting up virtual environment..."
cd "$APP_DIR"
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip -q
pip install flask werkzeug pytesseract pillow pdf2image -q
echo "  ✓ Done"

echo "[3/5] Initializing database..."
mkdir -p "$APP_DIR/instance" "$APP_DIR/static/uploads/invoices" "$APP_DIR/static/uploads/requests"
python3 -c "from app import init_db; init_db()"
echo "  ✓ Done"

echo "[4/5] Firewall..."
sudo ufw allow $APP_PORT/tcp > /dev/null 2>&1 || true
echo "  ✓ Done"

echo "[5/5] Installing systemd service..."
sudo bash -c "cat > /etc/systemd/system/${APP_NAME}.service << EOF
[Unit]
Description=FinanceFlow Finance Management System
After=network.target

[Service]
Type=simple
User=$CURRENT_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python $APP_DIR/app.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF"
sudo systemctl daemon-reload
sudo systemctl enable $APP_NAME
sudo systemctl restart $APP_NAME
echo "  ✓ Done"

SERVER_IP=$(hostname -I | awk '{print $1}')
echo ""
echo "====================================================="
echo "  ✅ FinanceFlow is running!"
echo "  URL:   http://$SERVER_IP:$APP_PORT"
echo "  Login: admin@financeflow.com / Admin@123"
echo "====================================================="
