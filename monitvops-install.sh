#!/usr/bin/env bash
# Monitvops — One-line installer for Linux / Amazon Linux 2023
set -e
BIN="/usr/local/bin/monitvops"
echo "Installing Monitvops binary..."
cp "$(dirname "$0")/monitvops-linux-x86_64" "$BIN"
chmod +x "$BIN"

# systemd service
cat > /etc/systemd/system/monitvops.service << SERVICE
[Unit]
Description=Monitvops Real-Time EC2 Monitoring
After=network.target

[Service]
Type=simple
ExecStart=/usr/local/bin/monitvops
Environment="MONITVOPS_PORT=5000"
Environment="MONITVOPS_NO_BROWSER=1"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
SERVICE

systemctl daemon-reload
systemctl enable monitvops
systemctl start monitvops
echo "✓ Monitvops installed and running!"
echo "  Dashboard: http://$(hostname -I | awk '{print $1}'):5000"
echo "  Manage: systemctl {start|stop|restart|status} monitvops"
