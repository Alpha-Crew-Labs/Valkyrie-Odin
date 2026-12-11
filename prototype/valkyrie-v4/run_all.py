"""VALKYRIE v4 — everything in one command, on Windows, macOS or Linux (the company-server entry point, MIGRATION.md).

  python run_all.py                    collect -> model -> snapshot -> check, then the server (:4134) and the owner apps
  python run_all.py --offline          no data collection (rebuild from the files in data/), server without the hourly job
  python run_all.py --serve-only       start the server and the apps only (no pipeline)
  python run_all.py --no-apps          the VALKYRIE server only
  python run_all.py --host 0.0.0.0     listen on every interface (a server that other PCs open by its name or IP)

What runs (the same set the research rail on the page links to):
  :4134  VALKYRIE (server.py: web page + /api + hourly EOD refresh, USD/KRW models once a weekday after 16:00)
  :8501  Quant Macro Terminal             macro/app.py                    (Streamlit)
  :8505  원/달러 전망 대시보드             fx/fx_forecast/app_fx.py        (Streamlit; FX_FORECAST_DIR in .env wins)
  :8511  채권 위기 진단 · 액션 플랜        bond/explainer_app.py           (Streamlit)
  :8512  주식 시장 진단 · 액션 플랜        equity/explainer_app.py         (Streamlit)
  :8765  VALKYRIE v3 기준본 (read-only)    ../valkyrie-v3 only, under /valkyrie-v3/ (nothing else in prototype/)

Every process uses this Python (run it with the venv's python). Logs go to logs/<name>.log. A port that already
answers is left alone (that app is already running). Ctrl+C (or SIGTERM) stops everything this script started; if
the VALKYRIE server itself dies, the script stops the apps and exits with code 1 so a service manager restarts it.
Defaults can also come from .env: VALKYRIE_HOST, VALKYRIE_PORT. ECOS_API_KEY / FRED_API_KEY from .env are passed to
every process (the 8505 app reads its keys from the environment only).
"""
from __future__ import annotations

import argparse
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from valkyrie.paths import FX_SRC, load_env  # noqa: E402

PY = sys.executable
LOGS = ROOT / "logs"
V3 = ROOT.parent / "valkyrie-v3"
V3_SERVER = r'''
import functools, http.server, os, socket, sys
host, port, P = sys.argv[1], int(sys.argv[2]), "/valkyrie-v3"


class H(http.server.SimpleHTTPRequestHandler):
    """This folder (prototype/valkyrie-v3) under /valkyrie-v3/ and nothing else. A plain 'python -m http.server' in
    prototype/ would also hand out valkyrie-v4/.env (keys), logs and runtime state to anyone on the network."""

    def send_head(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path in ("", "/", P):
            self.send_response(301)
            self.send_header("Location", P + "/")
            self.end_headers()
            return None
        if not path.startswith(P + "/"):
            self.send_error(404)
            return None
        return super().send_head()

    def translate_path(self, path):          # served root = this folder, so '..' can never leave it
        return super().translate_path(path[len(P):] if path.startswith(P + "/") else "/.none")


fam = socket.getaddrinfo(host or None, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)[0][0]
srv = type("S", (http.server.ThreadingHTTPServer,), {"address_family": fam})
srv((host, port), functools.partial(H, directory=os.getcwd())).serve_forever()
'''
STEPS = [  # (label, script, soft) — same order as CI (.github/workflows/pages.yml) and run.ps1
    ("00_RAW  NAVER Finance", "pipeline/collect_naver.py", True),
    ("00_RAW  research (CB Zero Finder / 38 / NAVER)", "pipeline/collect_research.py", True),
    ("00_RAW  ECOS / FRED", "pipeline/collect.py", True),
    ("40_FX   USD/KRW owner models (fx/, or FX_*_DIR in .env)", "pipeline/collect_fx.py", True),
    ("10_MODEL", "pipeline/model.py", False),
    ("20_SNAPSHOT + public bundle + FX page", "pipeline/snapshot.py", False),
    ("acceptance checks", "pipeline/check.py", False),
]


def apps(env: dict, host: str) -> list[dict]:
    st = ["-m", "streamlit", "run", None, "--server.headless", "true", "--server.address", host,
          "--browser.gatherUsageStats", "false", "--server.port"]
    fxd = Path(env["FX_FORECAST_DIR"]) if env.get("FX_FORECAST_DIR") and Path(env["FX_FORECAST_DIR"]).is_dir() \
        else FX_SRC / "fx_forecast"

    def streamlit(script: str, port: int) -> list[str]:
        a = list(st)
        a[3] = script
        return a + [str(port)]

    return [
        {"name": "macro", "port": 8501, "cwd": ROOT, "args": streamlit("macro/app.py", 8501), "path": "/"},
        {"name": "fx", "port": 8505, "cwd": fxd, "args": streamlit("app_fx.py", 8505), "path": "/",
         "skip": None if (fxd / "app_fx.py").exists() else "no fx/fx_forecast/app_fx.py"},
        {"name": "bond", "port": 8511, "cwd": ROOT, "args": streamlit("bond/explainer_app.py", 8511), "path": "/"},
        {"name": "equity", "port": 8512, "cwd": ROOT, "args": streamlit("equity/explainer_app.py", 8512), "path": "/"},
        {"name": "v3", "port": 8765, "cwd": V3, "args": ["-c", V3_SERVER, host, "8765"],
         "path": "/valkyrie-v3/", "skip": None if (V3 / "index.html").is_file() else "no prototype/valkyrie-v3"},
    ]


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # local checks never go through a proxy


def _knock(host: str) -> str:
    """Where to check a port: the bind address itself, or loopback when it means every interface."""
    return "127.0.0.1" if host in ("", "0.0.0.0", "::") else host


def answers(port: int, path: str = "/", host: str = "127.0.0.1", timeout: float = 2.0) -> bool:
    h = _knock(host)
    try:
        with _DIRECT.open(f"http://{'[%s]' % h if ':' in h else h}:{port}{path}", timeout=timeout) as r:
            return r.status < 500
    except Exception:  # noqa: BLE001
        return False


def listening(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((_knock(host), port), timeout=0.5):
            return True
    except OSError:
        return False


def start(name: str, args: list[str], cwd: Path, env: dict) -> subprocess.Popen:
    LOGS.mkdir(exist_ok=True)
    log = open(LOGS / f"{name}.log", "ab")
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    return subprocess.Popen([PY, *args], cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT, env=env, **kw)


def stop(procs: list[tuple]) -> None:
    for _, p in procs:
        if p.poll() is None:
            p.terminate()
    for _, p in procs:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()


def _sigterm(*_):
    raise KeyboardInterrupt      # a service manager's stop runs the same clean-up as Ctrl+C


def wait_for(items: list[tuple], limit: float, host: str) -> dict:
    t0, ok = time.time(), {}
    while time.time() - t0 < limit and len(ok) < len(items):
        for name, port, path in items:
            if name not in ok and answers(port, path, host):
                ok[name] = round(time.time() - t0)
        time.sleep(1.5)
    return ok


def main() -> int:
    if os.name == "posix" and not os.environ.get("TZ"):
        os.environ["TZ"] = "Asia/Seoul"   # collectors and the server count days and market hours in local time (CI sets TZ too)
        time.tzset()
    env_file = load_env()
    ap = argparse.ArgumentParser(description="VALKYRIE v4: pipeline + server + owner apps")
    ap.add_argument("--offline", action="store_true", help="skip data collection; server without the hourly refresh")
    ap.add_argument("--serve-only", action="store_true", help="no pipeline: start the server and the apps")
    ap.add_argument("--no-apps", action="store_true", help="the VALKYRIE server only")
    ap.add_argument("--host", default=env_file.get("VALKYRIE_HOST") or "127.0.0.1",
                    help="bind address for the server and the apps (0.0.0.0 = every interface)")
    ap.add_argument("--port", type=int, default=int(env_file.get("VALKYRIE_PORT") or 4134))
    a = ap.parse_args()

    child_env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    # fx_forecast (the 8505 app) reads its keys from the environment only, never from this .env: hand them over.
    child_env.update({k: env_file[k] for k in ("ECOS_API_KEY", "FRED_API_KEY")
                      if env_file.get(k) and not os.environ.get(k)})
    if not a.serve_only:
        for label, script, soft in STEPS:
            if a.offline and script.startswith("pipeline/collect"):
                continue
            print(f"==> {label}", flush=True)
            rc = subprocess.run([PY, script], cwd=str(ROOT), env=child_env).returncode
            if rc != 0:
                if soft:
                    print(f"    {label}: some sources failed (their previous data was kept)")
                else:
                    print(f"    {label} FAILED (exit {rc}) - stopping")
                    return rc

    procs: list[tuple[str, subprocess.Popen]] = []
    if listening(a.port, a.host):
        print(f"==> :{a.port} already answers - VALKYRIE server left as it is")
    else:
        args = ["server.py", "--host", a.host, "--port", str(a.port)] + (["--no-refresh"] if a.offline else [])
        procs.append(("server", start("server", args, ROOT, child_env)))
        print(f"==> VALKYRIE server :{a.port} starting (log: logs/server.log)")
    if not wait_for([("server", a.port, "/api/meta")], 180, a.host):
        print("    server did not answer within 180 s - see logs/server.log")

    table = []
    if not a.no_apps:
        todo = []
        for app in apps(env_file, a.host):
            if app.get("skip"):
                table.append((app["name"], app["port"], "skipped: " + app["skip"]))
            elif listening(app["port"], a.host):
                table.append((app["name"], app["port"], "already running"))
            else:
                procs.append((app["name"], start(app["name"], app["args"], app["cwd"], child_env)))
                todo.append(app)
        ok = wait_for([(x["name"], x["port"], x["path"]) for x in todo], 120, a.host)
        for x in todo:
            table.append((x["name"], x["port"], f"ok ({ok[x['name']]} s)" if x["name"] in ok
                          else f"no answer after 120 s - see logs/{x['name']}.log"))

    shown = "127.0.0.1" if a.host in ("127.0.0.1", "0.0.0.0") else a.host
    print(f"\nVALKYRIE  http://{shown}:{a.port}/" + ("   (other PCs: http://<this server's name or IP>:%d/)" % a.port
                                                    if a.host == "0.0.0.0" else ""))
    for name, port, state in sorted(table, key=lambda r: r[1]):
        print(f"  :{port}  {name:<7} {state}")
    if not procs:
        print("nothing started by this script")
        return 0
    print("\nCtrl+C stops what this script started.")
    signal.signal(signal.SIGTERM, _sigterm)
    try:
        while True:
            for name, p in procs:
                if p.poll() is not None:
                    print(f"  {name} exited (code {p.returncode}) - see logs/{name}.log")
                    procs.remove((name, p))
                    if name == "server":     # exit too, so systemd / Task Scheduler restarts the whole set
                        print("  the VALKYRIE server stopped - stopping the apps and exiting (code 1)")
                        stop(procs)
                        return 1
                    break
            if not procs:
                return 1
            time.sleep(5)
    except KeyboardInterrupt:
        print("\nstopping ...")
        stop(procs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
