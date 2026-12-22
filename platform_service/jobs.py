"""Durable database queue with bounded retries and fenced completion."""
import hashlib
import logging
import time
from uuid import uuid4
from sqlalchemy import select, update, and_, or_
from .db import runs, datasets, quarantine
from .validation import validate, Rules, InvalidDataset

log = logging.getLogger("dq.worker")
MAX_ATTEMPTS = 3
LEASE_SECONDS = 600

def claim(engine, now=None):
    now = time.time() if now is None else now
    eligible = or_(and_(runs.c.status == "queued", runs.c.available_at <= now),
                   and_(runs.c.status == "running", runs.c.lease_until <= now))
    with engine.begin() as conn:
        conn.execute(update(runs).where(eligible, runs.c.attempt >= MAX_ATTEMPTS)
                     .values(status="failed", error="Retry budget exhausted", finished_at=now,
                             lease_token=None, lease_until=None))
        statement = select(runs.c.id).where(eligible, runs.c.attempt < MAX_ATTEMPTS).order_by(runs.c.created_at).limit(1)
        if engine.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)
        job_id = conn.execute(statement).scalar()
        if not job_id:
            return None
        token = str(uuid4())
        result = conn.execute(update(runs).where(runs.c.id == job_id, eligible)
                     .values(status="running", attempt=runs.c.attempt + 1, started_at=now,
                             lease_until=now + LEASE_SECONDS, lease_token=token, error=None))
        if not result.rowcount:
            return None
        return dict(conn.execute(select(runs).where(runs.c.id == job_id)).mappings().one())

def finish(engine, job, stats, evidence):
    with engine.begin() as conn:
        # If the lease was reclaimed, the old worker may not write any results.
        result = conn.execute(update(runs).where(runs.c.id == job["id"], runs.c.status == "running",
                     runs.c.lease_token == job["lease_token"], runs.c.lease_until > time.time())
                     .values(status="succeeded", stats=stats, finished_at=time.time(), lease_token=None, lease_until=None))
        if not result.rowcount:
            return False
        for i in range(0, len(evidence), 1000):
            conn.execute(quarantine.insert(), [{"run_id": job["id"], **row} for row in evidence[i:i+1000]])
        return True

def fail(engine, job, message, permanent=False):
    now = time.time()
    retry = not permanent and job["attempt"] < MAX_ATTEMPTS
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.id == job["id"], runs.c.lease_token == job["lease_token"])
            .values(status="queued" if retry else "failed", error=message,
                    available_at=now + 2 ** job["attempt"], finished_at=None if retry else now,
                    lease_token=None, lease_until=None))

def process_one(engine, storage):
    job = claim(engine)
    if not job:
        return False
    start = time.perf_counter()
    try:
        with engine.connect() as conn:
            ds = conn.execute(select(datasets).where(datasets.c.id == job["dataset_id"],
                    datasets.c.workspace_id == job["workspace_id"])).mappings().one()
        content = storage.get(ds["object_key"])
        if hashlib.sha256(content).hexdigest() != ds["sha256"]:
            raise InvalidDataset("Dataset checksum mismatch")
        stats, evidence = validate(content, ds["format"], Rules.model_validate(job["rules"]))
        # This metric covers download, parsing and validation, not result persistence.
        stats["validation_seconds"] = round(time.perf_counter() - start, 6)
        stats["rows_per_second"] = round(stats["total"] / max(time.perf_counter() - start, 0.000001), 2)
        if finish(engine, job, stats, evidence):
            log.info("run=%s status=succeeded rows=%s", job["id"], stats["total"])
        else:
            log.warning("run=%s result discarded after lease loss", job["id"])
    except InvalidDataset as exc:
        fail(engine, job, str(exc), permanent=True)
    except Exception as exc:
        log.warning("run=%s transient failure type=%s", job["id"], type(exc).__name__)
        fail(engine, job, "Worker or storage failure")
    return True
