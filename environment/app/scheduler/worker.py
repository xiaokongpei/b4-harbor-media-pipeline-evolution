"""Baseline naive FIFO job worker (no priority preemption, DAG gating, or exponential backoff)."""
from __future__ import annotations

import uuid
from typing import Any

from app.common.config import PlatformConfig
from app.common.db import get_conn


class LegacyJobWorker:
    def __init__(self, config: PlatformConfig):
        self.config = config

    def enqueue_simple(self, asset_id: str, stage: str = "transcode") -> dict[str, Any]:
        job_id = f"job_{uuid.uuid4().hex[:10]}"
        now_ms = self.config.clock.now_ms()
        conn = get_conn(self.config.db_path)
        try:
            conn.execute(
                """
                INSERT INTO transcode_jobs (
                    job_id, job_key, asset_id, stage, priority, depends_on_json,
                    status, attempts, max_retries, base_backoff_ms, simulate_failures,
                    next_retry_at_ms, created_at_ms
                ) VALUES (?, ?, ?, ?, 50, '[]', 'queued', 0, 0, 0, 0, 0, ?)
                """,
                (job_id, f"legacy_{job_id}", asset_id, stage, now_ms),
            )
            conn.commit()
        finally:
            conn.close()
        return {"job_id": job_id, "asset_id": asset_id, "stage": stage, "status": "queued"}

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        conn = get_conn(self.config.db_path)
        try:
            row = conn.execute("SELECT * FROM transcode_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def run_fifo_once(self) -> dict[str, Any]:
        conn = get_conn(self.config.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM transcode_jobs WHERE status = 'queued' ORDER BY created_at_ms ASC, job_id ASC LIMIT 1"
            ).fetchone()
            if not row:
                return {"executed": None}
            now_ms = self.config.clock.now_ms()
            conn.execute(
                "UPDATE transcode_jobs SET status = 'completed', attempts = attempts + 1, started_at_ms = ?, finished_at_ms = ? WHERE job_id = ?",
                (now_ms, now_ms, row["job_id"]),
            )
            conn.commit()
            return {"executed": row["job_id"], "status": "completed"}
        finally:
            conn.close()
