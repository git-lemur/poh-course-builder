"""Thin PostgreSQL helpers + automatic SQL migrations."""
import glob
import json
import os
import time
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
import psycopg2.pool

from . import config

psycopg2.extras.register_default_jsonb(loads=json.loads)
_pool = None


def pool():
    global _pool
    if _pool is None:
        for attempt in range(30):
            try:
                _pool = psycopg2.pool.ThreadedConnectionPool(1, 10, config.DATABASE_URL)
                break
            except psycopg2.OperationalError:
                if attempt == 29:
                    raise
                time.sleep(2)
    return _pool


@contextmanager
def conn():
    c = pool().getconn()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        pool().putconn(c)


def _adapt(params):
    if params is None:
        return None
    # dicts / lists -> JSONB, except non-empty int lists which stay SQL arrays (for = ANY(%s))
    def conv(p):
        if isinstance(p, list) and p and all(isinstance(x, int) and not isinstance(x, bool) for x in p):
            return p
        return psycopg2.extras.Json(p) if isinstance(p, (dict, list)) else p
    return [conv(p) for p in params]


def query(sql, params=None):
    with conn() as c, c.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, _adapt(params))
        return [dict(r) for r in cur.fetchall()] if cur.description else []


def one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=None):
    query(sql, params)


def migrate():
    with conn() as c, c.cursor() as cur:
        cur.execute("SELECT pg_advisory_lock(424242)")
        cur.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())")
        cur.execute("SELECT name FROM schema_migrations")
        done = {r[0] for r in cur.fetchall()}
        for path in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "migrations", "*.sql"))):
            name = os.path.basename(path)
            if name not in done:
                cur.execute(open(path).read())
                cur.execute("INSERT INTO schema_migrations(name) VALUES (%s)", (name,))
                print(f"[migrate] applied {name}")
        cur.execute("SELECT pg_advisory_unlock(424242)")
