"""File exchange for a worker on another Docker host without a shared /data volume.

When APP_URL and WORKER_TOKEN are set on the worker, files it needs (uploaded PDFs) are downloaded from the app and
files it produces (figure crops, conversion/page caches) are uploaded back, through token-protected endpoints
(/api/worker/file). With a shared volume (the default compose setup) both functions are no-ops."""
import os

import httpx

from . import config


def remote() -> bool:
    return bool(config.APP_URL and config.WORKER_TOKEN)


def _rel(path):
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(config.DATA_DIR))
    if rel.startswith(".."):
        raise ValueError(f"{path} is outside DATA_DIR")
    return rel


def ensure_local(path):
    """Make sure a DATA_DIR file exists locally (downloads it from the app in remote-worker mode)."""
    if os.path.exists(path) or not remote():
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with httpx.stream("GET", f"{config.APP_URL}/api/worker/file", params={"path": _rel(path)},
                      headers={"X-Worker-Token": config.WORKER_TOKEN}, timeout=600) as r:
        r.raise_for_status()
        with open(path + ".part", "wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    os.replace(path + ".part", path)
    return path


def publish(path):
    """Copy a file the worker produced to the app (remote-worker mode only)."""
    if not remote() or not os.path.exists(path):
        return
    with open(path, "rb") as f:
        httpx.put(f"{config.APP_URL}/api/worker/file", params={"path": _rel(path)}, content=f.read(),
                  headers={"X-Worker-Token": config.WORKER_TOKEN}, timeout=600).raise_for_status()
