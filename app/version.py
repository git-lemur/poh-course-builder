"""App version: the committed VERSION file (single source of truth), displayed as v0.MINOR.PATCH.

APP_VERSION env overrides it (e.g. for local testing). The git SHA is internal metadata only (/api/version "sha")."""
import os
import re

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read_file(name):
    for p in (os.path.join(_ROOT, name), os.path.join(_ROOT, "app", name)):
        try:
            with open(p, encoding="utf-8") as f:
                v = f.read().strip()
            if v:
                return v
        except OSError:
            pass
    return ""


def _version():
    v = os.getenv("APP_VERSION", "").strip() or _read_file("VERSION") or "0.0.0"
    v = v.lstrip("vV")
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        v = "0.0.0"
    return "v" + v


VERSION = _version()  # e.g. "v0.2.0"
GIT_SHA = os.getenv("GIT_SHA", "").strip() or _read_file("GIT_SHA")
