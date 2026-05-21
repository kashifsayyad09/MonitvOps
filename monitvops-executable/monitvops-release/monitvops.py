"""
Monitvops — Real-Time EC2 Full-Stack Monitoring
Single-file executable application
Works on Windows, macOS, Linux (Amazon Linux 2023)
"""
import os, sys, time, json, threading, platform, socket, subprocess, logging, webbrowser
from datetime import datetime, timedelta
from collections import deque

# ── PyInstaller resource path helper ──
def resource_path(relative):
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)

import psutil
from flask import Flask, render_template, jsonify, request, send_from_directory
from flask_socketio import SocketIO, emit
from flask_cors import CORS

# ─────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("monitvops")

app = Flask(__name__, template_folder=resource_path('templates'),
            static_folder=resource_path('static'))
app.config["SECRET_KEY"] = "monitvops-exe-2024"
CORS(app, origins="*")
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading",
                    logger=False, engineio_logger=False)

PORT             = int(os.environ.get("MONITVOPS_PORT", 5000))
HISTORY_LEN      = 60
COLLECT_INTERVAL = 2

# ═══════════════════════════════════════════════════════
# TIER 1 — DATA LAYER  (psutil collectors)
# ═══════════════════════════════════════════════════════
class RingBuffer:
    def __init__(self, n=HISTORY_LEN):
        self.ts   = deque(maxlen=n)
        self.data = {}
    def push(self, ts, d):
        self.ts.append(ts)
        for k, v in d.items():
            self.data.setdefault(k, deque(maxlen=HISTORY_LEN)).append(v)
    def series(self, k): return list(self.data.get(k, []))
    def labels(self):    return list(self.ts)

ring       = RingBuffer()
agent_boot = time.time()
agent_info = {"running": True, "pid": os.getpid(), "version": "2.4.1",
               "host": socket.gethostname(), "metrics_sent": 0, "errors": 0,
               "platform": platform.system()}

_pnet = _pdisk = _ptime = None

# ── CPU ──
def collect_cpu():
    pct  = psutil.cpu_percent(interval=None)
    ct   = psutil.cpu_times_percent(interval=None)
    pcs  = psutil.cpu_percent(interval=None, percpu=True)
    freq = psutil.cpu_freq()
    ld   = psutil.getloadavg() if hasattr(psutil,"getloadavg") else (0,0,0)
    st   = psutil.cpu_stats()
    return dict(
        cpu_total   = round(pct,1),
        cpu_user    = round(ct.user,1),
        cpu_system  = round(ct.system,1),
        cpu_iowait  = round(getattr(ct,"iowait",0),1),
        cpu_steal   = round(getattr(ct,"steal",0),1),
        cpu_idle    = round(ct.idle,1),
        cpu_per_core       = [round(c,1) for c in pcs],
        cpu_count          = psutil.cpu_count(logical=False) or 1,
        cpu_count_logical  = psutil.cpu_count(logical=True)  or 1,
        cpu_freq_mhz       = round(freq.current,0) if freq else 0,
        load_1  = round(ld[0],2),
        load_5  = round(ld[1],2),
        load_15 = round(ld[2],2),
        ctx_switches = st.ctx_switches,
        interrupts   = st.interrupts,
    )

# ── Memory ──
def collect_mem():
    m = psutil.virtual_memory()
    s = psutil.swap_memory()
    return dict(
        mem_total_gb     = round(m.total/1e9,2),
        mem_used_gb      = round(m.used/1e9,2),
        mem_free_gb      = round(m.free/1e9,2),
        mem_cached_gb    = round(getattr(m,"cached",0)/1e9,2),
        mem_buffers_gb   = round(getattr(m,"buffers",0)/1e9,2),
        mem_available_gb = round(m.available/1e9,2),
        mem_percent      = round(m.percent,1),
        swap_total_gb    = round(s.total/1e9,2),
        swap_used_gb     = round(s.used/1e9,2),
        swap_percent     = round(s.percent,1),
    )

# ── Disk ──
def collect_disk():
    global _pdisk, _ptime
    io  = psutil.disk_io_counters()
    now = time.time()
    rm = wm = ri = wi = 0.0
    if _pdisk and _ptime:
        dt = now - _ptime
        if dt > 0:
            rm = max(0,round((io.read_bytes  - _pdisk.read_bytes)  / dt / 1e6,3))
            wm = max(0,round((io.write_bytes - _pdisk.write_bytes) / dt / 1e6,3))
            ri = max(0,int( (io.read_count  - _pdisk.read_count)  / dt))
            wi = max(0,int( (io.write_count - _pdisk.write_count) / dt))
    _pdisk = io
    parts = []
    for p in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(p.mountpoint)
            parts.append(dict(device=p.device, mountpoint=p.mountpoint, fstype=p.fstype,
                total_gb=round(u.total/1e9,1), used_gb=round(u.used/1e9,1),
                free_gb=round(u.free/1e9,1),   percent=round(u.percent,1)))
        except Exception: pass
    return dict(disk_read_mbs=rm, disk_write_mbs=wm,
                disk_read_iops=ri, disk_write_iops=wi, partitions=parts)

# ── Network ──
def collect_net():
    global _pnet, _ptime
    net = psutil.net_io_counters()
    now = time.time()
    rx=tx=rp=tp=0.0
    if _pnet and _ptime:
        dt = now - _ptime
        if dt > 0:
            rx = max(0,round((net.bytes_recv   - _pnet.bytes_recv)   / dt / 1e6,3))
            tx = max(0,round((net.bytes_sent   - _pnet.bytes_sent)   / dt / 1e6,3))
            rp = max(0,int( (net.packets_recv - _pnet.packets_recv) / dt))
            tp = max(0,int( (net.packets_sent - _pnet.packets_sent) / dt))
    _pnet  = net
    _ptime = now
    st = {}
    try:
        for c in psutil.net_connections(kind="tcp"):
            s = c.status or "UNKNOWN"
            st[s] = st.get(s,0) + 1
    except Exception: pass
    return dict(net_rx_mbs=rx, net_tx_mbs=tx, net_rx_pps=rp, net_tx_pps=tp,
                net_rx_bytes=net.bytes_recv, net_tx_bytes=net.bytes_sent,
                conn_established=st.get("ESTABLISHED",0),
                conn_time_wait  =st.get("TIME_WAIT",0),
                conn_close_wait =st.get("CLOSE_WAIT",0),
                conn_total=sum(st.values()))

# ── Processes ──
def collect_procs():
    procs = []
    attrs = ["pid","name","username","status","cpu_percent",
             "memory_percent","num_threads","cmdline","create_time","num_fds"]
    try:
        pl = sorted(psutil.process_iter(attrs),
                    key=lambda p: p.info.get("cpu_percent",0) or 0, reverse=True)[:20]
        for p in pl:
            try:
                i   = p.info
                cmd = " ".join(i.get("cmdline") or [i.get("name","?")])[:80]
                age = time.time() - (i.get("create_time") or time.time())
                procs.append(dict(pid=i["pid"], name=(i.get("name","?"))[:20],
                    user=(i.get("username") or "?")[:12], status=i.get("status","?"),
                    cpu=round(i.get("cpu_percent") or 0,1),
                    mem=round(i.get("memory_percent") or 0,2),
                    threads=i.get("num_threads",0), fds=i.get("num_fds",0) or 0,
                    uptime=str(timedelta(seconds=int(age))), cmd=cmd or "?"))
            except Exception: pass
    except Exception: pass
    counts = {"total":0,"running":0,"sleeping":0,"zombie":0}
    try:
        for p in psutil.process_iter(["status"]):
            try:
                s = p.info["status"]; counts["total"] += 1
                if   s == psutil.STATUS_RUNNING:  counts["running"]  += 1
                elif s == psutil.STATUS_SLEEPING: counts["sleeping"] += 1
                elif s == psutil.STATUS_ZOMBIE:   counts["zombie"]   += 1
            except Exception: pass
    except Exception: pass
    return {"processes": procs, "counts": counts}

# ── Sysinfo ──
def collect_sysinfo():
    u  = platform.uname()
    bt = psutil.boot_time()
    os_name = platform.platform()
    try:
        with open("/etc/os-release") as f:
            info = dict(l.strip().split("=",1) for l in f if "=" in l)
            os_name = info.get("PRETTY_NAME", os_name).strip('"')
    except Exception: pass
    return dict(hostname=u.node, os=os_name, kernel=u.release, arch=u.machine,
        cpu_model   = platform.processor() or u.processor or "Unknown",
        cpu_cores   = psutil.cpu_count(logical=False) or 1,
        cpu_threads = psutil.cpu_count(logical=True)  or 1,
        total_ram_gb= round(psutil.virtual_memory().total/1e9,1),
        boot_time   = datetime.fromtimestamp(bt).strftime("%Y-%m-%d %H:%M:%S"),
        uptime      = str(timedelta(seconds=int(time.time()-bt))),
        python      = platform.python_version(),
        exe_mode    = getattr(sys,"frozen",False),
        agent_version = "2.4.1",
    )

# ── Connections ──
def collect_connections():
    conns = []
    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.status == "ESTABLISHED" and c.raddr:
                name = "?"
                try:
                    if c.pid: name = psutil.Process(c.pid).name()
                except Exception: pass
                conns.append(dict(lport=c.laddr.port if c.laddr else 0,
                    rhost=c.raddr.ip if c.raddr else "?",
                    rport=c.raddr.port if c.raddr else 0,
                    state=c.status, pid=c.pid or 0, proc=name))
    except Exception: pass
    return conns[:15]

# ── Open ports ──
def collect_ports():
    ports=[]; seen=set()
    try:
        for c in psutil.net_connections(kind="inet"):
            if c.status=="LISTEN" and c.laddr:
                p = c.laddr.port
                if p in seen: continue
                seen.add(p)
                name="kernel"
                try:
                    if c.pid: name=psutil.Process(c.pid).name()
                except Exception: pass
                ports.append(dict(port=p, proto="tcp", proc=name, pid=c.pid or 0))
    except Exception: pass
    return sorted(ports, key=lambda x: x["port"])[:20]

# ── Services ──
def collect_services():
    svcs = []
    try:
        r = subprocess.run(["systemctl","list-units","--type=service",
                            "--all","--no-pager","--plain","--no-legend"],
                           capture_output=True, text=True, timeout=5)
        for line in r.stdout.strip().split("\n")[:25]:
            p = line.split()
            if len(p) >= 4:
                svcs.append({"name":p[0].replace(".service",""),
                             "load":p[1],"active":p[2],"sub":p[3]})
    except Exception: pass
    return svcs

# ── Master collect ──
def collect_all():
    ts  = datetime.now().strftime("%H:%M:%S")
    cpu = collect_cpu()
    mem = collect_mem()
    dsk = collect_disk()
    net = collect_net()
    prc = collect_procs()

    flat = {**cpu, **mem, **dsk, **net}
    ring.push(ts, flat)
    agent_info["metrics_sent"] += 1

    return dict(
        timestamp = ts,
        cpu       = cpu,
        memory    = mem,
        disk      = dsk,
        network   = net,
        processes = prc,
        agent     = {**agent_info, "uptime": str(timedelta(seconds=int(time.time()-agent_boot)))},
        history   = dict(
            timestamps      = ring.labels(),
            cpu_total       = ring.series("cpu_total"),
            cpu_user        = ring.series("cpu_user"),
            cpu_system      = ring.series("cpu_system"),
            cpu_iowait      = ring.series("cpu_iowait"),
            mem_used_gb     = ring.series("mem_used_gb"),
            mem_cached_gb   = ring.series("mem_cached_gb"),
            mem_buffers_gb  = ring.series("mem_buffers_gb"),
            disk_read_mbs   = ring.series("disk_read_mbs"),
            disk_write_mbs  = ring.series("disk_write_mbs"),
            disk_read_iops  = ring.series("disk_read_iops"),
            disk_write_iops = ring.series("disk_write_iops"),
            net_rx_mbs      = ring.series("net_rx_mbs"),
            net_tx_mbs      = ring.series("net_tx_mbs"),
            net_rx_pps      = ring.series("net_rx_pps"),
            net_tx_pps      = ring.series("net_tx_pps"),
            load_1          = ring.series("load_1"),
            load_5          = ring.series("load_5"),
            load_15         = ring.series("load_15"),
            conn_established= ring.series("conn_established"),
            conn_time_wait  = ring.series("conn_time_wait"),
        ),
    )

# ═══════════════════════════════════════════════════════
# TIER 2 — SERVICE LAYER  (background thread + emitter)
# ═══════════════════════════════════════════════════════
_latest = {}
_lock   = threading.Lock()

def _bg_collector():
    psutil.cpu_percent(interval=None)
    psutil.cpu_percent(interval=None, percpu=True)
    time.sleep(1)
    while agent_info["running"]:
        try:
            data = collect_all()
            with _lock:
                global _latest
                _latest = data
            socketio.emit("metrics", data)
            log.info(f"[{data['timestamp']}] "
                     f"CPU:{data['cpu']['cpu_total']}%  "
                     f"MEM:{data['memory']['mem_percent']}%  "
                     f"NET:{data['network']['net_rx_mbs']:.1f}/{data['network']['net_tx_mbs']:.1f}MB/s  "
                     f"PROCS:{data['processes']['counts']['total']}")
        except Exception as e:
            agent_info["errors"] += 1
            log.error(f"Collector error: {e}", exc_info=True)
        time.sleep(COLLECT_INTERVAL)

# ═══════════════════════════════════════════════════════
# TIER 3 — UI LAYER  (routes served by this process)
# ═══════════════════════════════════════════════════════

@app.route("/")
def index():
    return render_template("index.html")

# ── REST API ──
@app.route("/api/health")
def api_health():
    return jsonify({"status":"ok","service":"monitvops","version":"2.4.1",
                    "uptime":str(timedelta(seconds=int(time.time()-agent_boot))),
                    "exe":getattr(sys,"frozen",False)})

@app.route("/api/sysinfo")
def api_sysinfo():
    return jsonify(collect_sysinfo())

@app.route("/api/metrics")
def api_metrics():
    with _lock:
        return jsonify(_latest)

@app.route("/api/connections")
def api_connections():
    return jsonify(collect_connections())

@app.route("/api/ports")
def api_ports():
    return jsonify(collect_ports())

@app.route("/api/services")
def api_services():
    return jsonify(collect_services())

@app.route("/api/agent/status")
def api_agent_status():
    return jsonify({**agent_info,
                    "uptime":str(timedelta(seconds=int(time.time()-agent_boot))),
                    "collect_interval":COLLECT_INTERVAL,"history_len":HISTORY_LEN,
                    "port":PORT,"exe_mode":getattr(sys,"frozen",False)})

@app.route("/api/agent/restart", methods=["POST"])
def api_agent_restart():
    agent_info["metrics_sent"] = 0; agent_info["errors"] = 0
    return jsonify({"status":"restarted","pid":os.getpid()})

# SocketIO
@socketio.on("connect")
def on_connect():
    log.info(f"WS client: {request.sid}")
    with _lock:
        if _latest: emit("metrics", _latest)

@socketio.on("disconnect")
def on_disconnect():
    log.info(f"WS disconnect: {request.sid}")

# ═══════════════════════════════════════════════════════
# ENTRY POINT
# ═══════════════════════════════════════════════════════
def open_browser():
    time.sleep(2)
    url = f"http://localhost:{PORT}"
    log.info(f"Opening browser: {url}")
    webbrowser.open(url)

if __name__ == "__main__":
    print("=" * 60)
    print("  Monitvops — Real-Time EC2 Full-Stack Monitor v2.4.1")
    print(f"  PID: {os.getpid()}  |  Platform: {platform.system()}")
    print(f"  Dashboard: http://localhost:{PORT}")
    print("  Press Ctrl+C to stop")
    print("=" * 60)

    t_col = threading.Thread(target=_bg_collector, daemon=True)
    t_col.start()

    # Auto-open browser (can disable with MONITVOPS_NO_BROWSER=1)
    if not os.environ.get("MONITVOPS_NO_BROWSER"):
        threading.Thread(target=open_browser, daemon=True).start()

    socketio.run(app, host="0.0.0.0", port=PORT,
                 debug=False, allow_unsafe_werkzeug=True)
