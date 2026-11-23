"""Start the prepared local OSRM container and wait for a successful route response."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen


CONTAINER = "chrisdispatch-osrm"
IMAGE = "osrm/osrm-backend:latest"
LOCAL_URL = "http://127.0.0.1:5000"
DATA = Path(__file__).resolve().parents[1] / "data" / "osrm"
ROUTE = "/route/v1/driving/-73.51757,45.40021;-73.5673,45.5017?overview=false"


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=20)


def wait_until(check, seconds):
    deadline = time.monotonic() + seconds
    while True:
        if check():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(2)


def docker_ready():
    try:
        return docker("info", "--format", "{{.ServerVersion}}").returncode == 0
    except subprocess.TimeoutExpired:
        return False


def osrm_ready(url):
    try:
        with urlopen(url + ROUTE, timeout=2) as response:
            return json.load(response).get("code") == "Ok"
    except (URLError, OSError, ValueError):
        return False


def start_local():
    if not shutil.which("docker"):
        raise RuntimeError("Docker CLI was not found. Install Docker Desktop to use local OSRM.")
    if not docker_ready():
        desktop = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker/Docker/Docker Desktop.exe"
        if desktop.is_file():
            print("[OSRM] Starting Docker Desktop...", flush=True)
            subprocess.Popen([str(desktop)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        if not wait_until(docker_ready, 60):
            raise RuntimeError("Docker engine did not become ready.")

    state = docker("container", "inspect", "--format", "{{.State.Status}}", CONTAINER)
    if state.returncode != 0:
        if not (DATA / "quebec.osrm.mldgr").is_file():
            raise RuntimeError("Quebec routing data is missing. Prepare it with scripts/osrm-setup.sh.")
        print("[OSRM] Creating container from the local image and prepared Quebec data...", flush=True)
        result = docker("run", "-d", "--pull=never", "--name", CONTAINER, "-p", "127.0.0.1:5000:5000",
                        "--mount", f"type=bind,source={DATA},target=/data,readonly",
                        IMAGE, "osrm-routed", "--algorithm", "mld", "/data/quebec.osrm")
    elif state.stdout.strip() != "running":
        print(f"[OSRM] Starting {CONTAINER}...", flush=True)
        args = ("unpause", CONTAINER) if state.stdout.strip() == "paused" else ("start", CONTAINER)
        result = docker(*args)
    else:
        return
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "The OSRM container could not be started.")


def main():
    url = (os.environ.get("CHRISDISPATCH_OSRM_URL") or LOCAL_URL).rstrip("/")
    if url not in (LOCAL_URL, "http://localhost:5000"):
        print("[OSRM] Using the configured OSRM service.")
        return 0
    try:
        start_local()
        print("[OSRM] Waiting for the local routing service...", flush=True)
        if not wait_until(lambda: osrm_ready(url), 90):
            raise RuntimeError(f"Route check timed out. Inspect with: docker logs --tail 30 {CONTAINER}")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        print(f"[OSRM] WARNING: {error}")
        return 1
    print("[OSRM] Ready on 127.0.0.1:5000")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
