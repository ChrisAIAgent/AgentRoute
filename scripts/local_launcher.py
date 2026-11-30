import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 18000
URL = f"http://127.0.0.1:{PORT}"
AUTH_FILE = ROOT / "deploy" / "local-auth.json"


def healthy():
    try:
        with urllib.request.urlopen(f"{URL}/api/health", timeout=2) as response:
            return json.load(response).get("status") == "ok"
    except (OSError, ValueError):
        return False


def listener_pid():
    result = subprocess.run(
        ["netstat", "-ano", "-p", "tcp"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "TCP" and parts[3] == "LISTENING":
            if parts[1].endswith(f":{PORT}"):
                return int(parts[4])
    return None


def command_line(pid):
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not powershell:
        raise RuntimeError("PowerShell is required to verify the process on port 18000")
    script = (
        "$p = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'; "
        "if ($null -eq $p) {{ exit 3 }}; $p.CommandLine"
    ).format(pid=pid)
    result = subprocess.run(
        [powershell, "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"Cannot inspect process {pid}")
    return result.stdout.strip()


def stop_existing():
    pid = listener_pid()
    if pid is None:
        return
    line = command_line(pid)
    if "uvicorn" not in line or "app.main:app" not in line or str(PORT) not in line:
        raise RuntimeError(
            f"Port {PORT} is occupied by PID {pid}, but it is not the ChrisDispatch uvicorn process"
        )
    print(f"[launcher] Stopping ChrisDispatch PID {pid}...", flush=True)
    subprocess.run(["taskkill", "/PID", str(pid), "/T"], capture_output=True, text=True, timeout=15)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if listener_pid() is None:
            return
        time.sleep(0.2)
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, text=True, timeout=15)
    if listener_pid() is not None:
        raise RuntimeError(f"Port {PORT} is still occupied after stopping PID {pid}")


def port_free():
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", PORT)) != 0


def git_commit():
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.stdout.strip() if result.returncode == 0 else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def configure_accounts():
    configured = os.environ.get("CHRISDISPATCH_AUTH_ACCOUNTS", "")
    if configured:
        accounts = json.loads(configured)
    elif AUTH_FILE.is_file():
        accounts = json.loads(AUTH_FILE.read_text(encoding="utf-8-sig"))
    else:
        return [], None
    if not isinstance(accounts, dict) or not accounts or any(
        not isinstance(name, str) or not name.strip()
        or not isinstance(password, str) or not password
        for name, password in accounts.items()
    ):
        raise RuntimeError(f"Invalid account configuration in {AUTH_FILE}")
    value = configured or json.dumps(accounts, ensure_ascii=False, separators=(",", ":"))
    return sorted(accounts), value


def build_frontend(rebuild):
    if rebuild:
        npm = "npm.cmd" if os.name == "nt" else "npm"
        print("[web] Forced frontend rebuild...", flush=True)
        result = subprocess.run([npm, "run", "build"], cwd=ROOT / "web")
        if result.returncode:
            raise RuntimeError("Frontend rebuild failed")
        return
    print("[web] Checking frontend build...", flush=True)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "ensure_web_build.py")],
        cwd=ROOT,
    )
    if result.returncode:
        print("[web][WARN] Frontend freshness check failed; continuing with existing dist", flush=True)


def start_osrm(env):
    os.environ.setdefault("CHRISDISPATCH_OSRM_URL", "http://127.0.0.1:5000")
    env["CHRISDISPATCH_OSRM_URL"] = os.environ["CHRISDISPATCH_OSRM_URL"]
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "start_osrm.py")],
        cwd=ROOT,
        env=env,
    )
    if result.returncode:
        print("[OSRM][WARN] Local OSRM did not pass its route check", flush=True)


def open_browser():
    if os.environ.get("NO_BROWSER"):
        return

    def launch():
        try:
            os.startfile(URL)
        except OSError:
            pass

    threading.Timer(2.0, launch).start()


def main():
    parser = argparse.ArgumentParser(description="Start the local ChrisDispatch service")
    parser.add_argument("--restart", action="store_true", help="restart only the ChrisDispatch process on port 18000")
    parser.add_argument("--rebuild", action="store_true", help="force a frontend rebuild and restart")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args()

    print("============================================")
    print("  Foodsup Dispatch - local launcher")
    print(f"  Source commit: {git_commit()}")
    print("============================================", flush=True)

    restart = args.restart or args.rebuild
    if healthy():
        if not restart:
            print(f"[INFO] ChrisDispatch is already running at {URL}")
            if not args.no_browser:
                open_browser()
            return 0
        stop_existing()
    elif listener_pid() is not None:
        stop_existing()

    build_frontend(args.rebuild)
    accounts, accounts_env = configure_accounts()
    if accounts:
        print(f"[auth] Local accounts: {', '.join(accounts)}")

    env = os.environ.copy()
    if accounts_env:
        env["CHRISDISPATCH_AUTH_ACCOUNTS"] = accounts_env
    env["CHRISDISPATCH_AUTH_SECURE"] = "0"
    start_osrm(env)
    if not port_free():
        raise RuntimeError(f"Port {PORT} is occupied by another process")

    print(f"[launcher] URL: {URL}")
    print("[launcher] Stop: press Ctrl+C or close this window", flush=True)
    if not args.no_browser:
        open_browser()
    return subprocess.run(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=ROOT,
        env=env,
    ).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
