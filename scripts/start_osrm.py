"""Start the prepared local OSRM container and wait for a successful route response."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen


CONTAINER = "chrisdispatch-osrm"
IMAGE = "osrm/osrm-backend:latest"
LOCAL_URL = "http://127.0.0.1:5000"
ROOT = Path(__file__).resolve().parents[1]
DATA = (ROOT / os.environ.get("CHRISDISPATCH_OSRM_DATA_DIR", "data/osrm")).resolve()
DATASET = os.environ.get("CHRISDISPATCH_OSRM_DATASET", "quebec.osrm")
PROBE = os.environ.get("CHRISDISPATCH_OSRM_PROBE") or (
    "-73.51757,45.40021;-73.5673,45.5017" if DATASET == "quebec.osrm" else ""
)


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
        with urlopen(f"{url}/route/v1/driving/{PROBE}?overview=false&radiuses=5000;5000", timeout=2) as response:
            return json.load(response).get("code") == "Ok"
    except (URLError, OSError, ValueError):
        return False


def start_local():
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*\.osrm", DATASET):
        raise RuntimeError("CHRISDISPATCH_OSRM_DATASET must be a .osrm file name without a directory.")
    if not re.fullmatch(r"-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?;-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?", PROBE):
        raise RuntimeError("Set CHRISDISPATCH_OSRM_PROBE to two local lon,lat points separated by a semicolon.")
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
    container_index = f"/data/{DATASET}"
    if state.returncode == 0:
        command = docker("container", "inspect", "--format", "{{json .Config.Cmd}}", CONTAINER)
        if command.returncode or container_index not in json.loads(command.stdout):
            raise RuntimeError(f"The existing {CONTAINER} uses another index. Select a separate OSRM service or recreate that container with the intended data.")
    if state.returncode != 0:
        if not (DATA / DATASET).is_file() or not (DATA / f"{DATASET}.mldgr").is_file():
            raise RuntimeError(f"Prepared routing data for {DATASET} is missing in {DATA}.")
        print(f"[OSRM] Creating container with {DATASET}...", flush=True)
        result = docker("run", "-d", "--pull=never", "--name", CONTAINER, "-p", "127.0.0.1:5000:5000",
                        "--mount", f"type=bind,source={DATA},target=/data,readonly",
                        IMAGE, "osrm-routed", "--algorithm", "mld", container_index)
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
