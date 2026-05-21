========================================
  Monitvops v2.4.1 — Compiled Executable
  Real-Time EC2 Full-Stack Monitor
========================================

FILES:
  monitvops-linux-x86_64  — Linux ELF executable (Amazon Linux 2023 / Ubuntu / RHEL)
  monitvops.py            — Python source (rebuild for other platforms)
  install-linux.sh        — Auto-install + systemd service
  README.txt              — This file

QUICK RUN:
  Linux/EC2:
    chmod +x monitvops-linux-x86_64
    ./monitvops-linux-x86_64
    → Opens http://localhost:5000 in browser

  Custom port:
    MONITVOPS_PORT=8080 ./monitvops-linux-x86_64

  No browser (server mode):
    MONITVOPS_NO_BROWSER=1 ./monitvops-linux-x86_64

INSTALL AS SERVICE (Amazon Linux 2023 / systemd):
  sudo bash install-linux.sh
  → Runs on boot, manages with systemctl

REBUILD FOR OTHER PLATFORMS:
  Windows .exe:
    pip install pyinstaller flask flask-socketio flask-cors psutil eventlet
    pyinstaller --onefile --name monitvops --add-data "templates;templates" monitvops.py

  macOS:
    pyinstaller --onefile --name monitvops --add-data "templates:templates" monitvops.py

DASHBOARD PAGES:
  / Overview      — CPU, MEM, Disk, Net, Load, TCP, Live logs
  / CPU & Load    — Per-core heatmap, user/sys/iowait breakdown
  / Memory        — Used/cache/buffers/swap history
  / Disk & I/O    — MB/s, IOPS, filesystem usage
  / Network       — MB/s, pps, TCP connection states
  / Processes     — Top 20 real processes, sorted by CPU/MEM
  / Connections   — Live TCP + listening ports
  / Services      — systemd unit states
  / Alerts        — Real threshold-based alerts

REST API:
  GET  /api/health         — Agent health check
  GET  /api/sysinfo        — Host static info
  GET  /api/metrics        — Full snapshot + 60s history
  GET  /api/connections    — Active TCP connections
  GET  /api/ports          — Listening ports
  GET  /api/services       — systemd services
  POST /api/agent/restart  — Reset counters
  WS   /socket.io          — Real-time push every 2s

ENVIRONMENT VARIABLES:
  MONITVOPS_PORT=5000      — Web server port (default: 5000)
  MONITVOPS_NO_BROWSER=1   — Don't auto-open browser

SIZE: ~20MB (self-contained, no Python install required)
