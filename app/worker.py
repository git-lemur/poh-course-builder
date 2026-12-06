"""Background worker: polls the jobs table (FOR UPDATE SKIP LOCKED) and runs pipeline jobs."""
import time
import traceback

from . import db, pipeline


def claim():
    return db.one("""UPDATE jobs SET status='running', started_at=now(), error=NULL WHERE id = (
                       SELECT id FROM jobs WHERE status='queued' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
                     RETURNING *""")


def main():
    db.migrate()
    db.execute("UPDATE jobs SET status='queued' WHERE status='running'")  # recover after restart
    print("[worker] ready")
    while True:
        job = claim()
        if not job:
            time.sleep(3)
            continue
        j = pipeline.Job(job["id"])
        try:
            pipeline.HANDLERS[job["type"]](j, job["payload"])
            db.execute("UPDATE jobs SET status='done', finished_at=now() WHERE id=%s", [job["id"]])
        except Exception as e:
            traceback.print_exc()
            db.execute("UPDATE jobs SET status='failed', error=%s, finished_at=now() WHERE id=%s", [str(e)[:2000], job["id"]])


if __name__ == "__main__":
    main()
