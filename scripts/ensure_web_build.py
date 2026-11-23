"""Ensure web/dist is fresh before launch.

Rebuild only when dist is missing or any frontend source is newer than
dist/index.html. Best-effort: if npm is absent or the build fails, warn and
let the launcher serve the existing dist (never hard-fail the launch).
"""
import glob
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
DIST = os.path.join(WEB, "dist", "index.html")
SRC_PATTERNS = ["src/**/*", "public/**/*", "package.json", "index.html",
                "vite.config.*", "tsconfig*.json"]


def newest_src_mtime():
    files = []
    for pat in SRC_PATTERNS:
        files += glob.glob(os.path.join(WEB, pat), recursive=True)
    return max((os.path.getmtime(f) for f in files if os.path.isfile(f)), default=0.0)


def main():
    if os.path.exists(DIST) and newest_src_mtime() <= os.path.getmtime(DIST):
        print("[web] dist up to date - skip build")
        return 0
    print("[web] dist missing or stale - rebuilding (npm run build)...")
    npm = "npm.cmd" if os.name == "nt" else "npm"
    try:
        result = subprocess.run([npm, "run", "build"], cwd=WEB)
    except FileNotFoundError:
        print("[web][WARN] npm not found - serving existing dist (may be stale).")
        print("           Build manually: cd web && npm ci && npm run build")
        return 0
    if result.returncode != 0:
        print("[web][WARN] build failed - serving existing dist (may be stale).")
    else:
        print("[web] build ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())