"""Versions of the Plan local optimization engine."""

import os

LOCAL_ENGINE_NAME = "ChrisDispatchEngine"
DEFAULT_LOCAL_ENGINE_VERSION = "v1.0"
LEGACY_LOCAL_ENGINE_VERSION = "legacy"
LOCAL_ENGINE_RELEASES = {
    DEFAULT_LOCAL_ENGINE_VERSION: "分档回算、片区连送和配送方向评分",
    LEGACY_LOCAL_ENGINE_VERSION: "历史版里程、工时、迟到和超班加权搜索",
}
LOCAL_ENGINE_VERSION = os.getenv("CHRISDISPATCH_LOCAL_ENGINE_VERSION", DEFAULT_LOCAL_ENGINE_VERSION)

if LOCAL_ENGINE_VERSION not in LOCAL_ENGINE_RELEASES:
    raise ValueError("CHRISDISPATCH_LOCAL_ENGINE_VERSION must be one of: " + ", ".join(LOCAL_ENGINE_RELEASES))


def local_engine_identity(version):
    return {"name": LOCAL_ENGINE_NAME, "version": version}
