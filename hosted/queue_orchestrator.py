"""Queue-backed multi-agent orchestrator skeleton.

This is a local/dev reference implementation using sqlite for durability.
In production, replace with Redis/SQS/NATS while keeping the same interfaces.
"""

from __future__ import annotations

import dataclasses
import json
import queue
import sqlite3
import threading
import time
import traceback
from pathlib import Path
from typing import Callable


@dataclasses.dataclass
class Job:
    id: int
    tenant_id: str
    run_id: str
    stage: str
    payload: dict
    attempts: int
    max_attempts: int


class SQLiteJobQueue:
    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self):
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  tenant_id TEXT NOT NULL,
                  run_id TEXT NOT NULL,
                  stage TEXT NOT NULL,
                  payload TEXT NOT NULL,
                  status TEXT NOT NULL DEFAULT 'queued',
                  attempts INTEGER NOT NULL DEFAULT 0,
                  max_attempts INTEGER NOT NULL DEFAULT 3,
                  last_error TEXT,
                  created_at INTEGER NOT NULL,
                  updated_at INTEGER NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status_stage ON jobs(status, stage, id)")

    def enqueue(self, tenant_id: str, run_id: str, stage: str, payload: dict, max_attempts: int = 3) -> int:
        now = int(time.time())
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO jobs (tenant_id, run_id, stage, payload, status, attempts, max_attempts, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'queued', 0, ?, ?, ?)
                """,
                (tenant_id, run_id, stage, json.dumps(payload), max_attempts, now, now),
            )
            return int(cur.lastrowid)

    def claim(self, stage: str) -> Job | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status='queued' AND stage=? ORDER BY id LIMIT 1",
                (stage,),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE jobs SET status='running', updated_at=?, attempts=attempts+1 WHERE id=?",
                (int(time.time()), row["id"]),
            )
            return Job(
                id=row["id"],
                tenant_id=row["tenant_id"],
                run_id=row["run_id"],
                stage=row["stage"],
                payload=json.loads(row["payload"]),
                attempts=row["attempts"] + 1,
                max_attempts=row["max_attempts"],
            )

    def complete(self, job_id: int):
        with self._connect() as conn:
            conn.execute("UPDATE jobs SET status='done', updated_at=? WHERE id=?", (int(time.time()), job_id))

    def fail(self, job: Job, error: str):
        with self._connect() as conn:
            status = "queued" if job.attempts < job.max_attempts else "failed"
            conn.execute(
                "UPDATE jobs SET status=?, last_error=?, updated_at=? WHERE id=?",
                (status, error[:4000], int(time.time()), job.id),
            )


class Orchestrator:
    def __init__(self, queue_db_path: str):
        self.q = SQLiteJobQueue(queue_db_path)
        self.handlers: dict[str, Callable[[Job], None]] = {}
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()

    def register_stage(self, stage: str, handler: Callable[[Job], None]):
        self.handlers[stage] = handler

    def enqueue_run(self, tenant_id: str, run_id: str, initial_payload: dict):
        # Canonical pipeline skeleton. Expand per product stage graph.
        self.q.enqueue(tenant_id, run_id, "planner", initial_payload)

    def _worker_loop(self, stage: str, poll_seconds: float):
        handler = self.handlers[stage]
        while not self._stop.is_set():
            job = self.q.claim(stage)
            if not job:
                time.sleep(poll_seconds)
                continue
            try:
                handler(job)
                self.q.complete(job.id)
            except Exception as e:
                self.q.fail(job, f"{e}\n{traceback.format_exc()}")

    def start(self, poll_seconds: float = 1.0):
        self._stop.clear()
        for stage in self.handlers.keys():
            t = threading.Thread(target=self._worker_loop, args=(stage, poll_seconds), daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = 5.0):
        self._stop.set()
        end = time.time() + timeout
        for t in self._threads:
            remaining = end - time.time()
            if remaining <= 0:
                break
            t.join(timeout=remaining)
        self._threads.clear()
