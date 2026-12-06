"""Build version: env APP_VERSION > VERSION file written by the Docker build > "dev"."""
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read():
    v = os.getenv("APP_VERSION", "").strip()
    if v:
        return v
    for p in (os.path.join(_ROOT, "VERSION"), os.path.join(_ROOT, "app", "VERSION")):
        try:
            with open(p, encoding="utf-8") as f:
                v = f.read().strip()
            if v:
                return v
        except OSError:
            pass
    return "dev"


VERSION = _read()
