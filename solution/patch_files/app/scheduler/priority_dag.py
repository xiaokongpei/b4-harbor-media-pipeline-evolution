"""M4: Priority-preemptive DAG scheduler with exponential backoff retry and concurrency idempotency."""
from __future__ import annotations

import json
import uuid
from typing import Any

from app.common.config import PlatformConfig
from app.common.db import get_conn


class SchedulerError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class PriorityDAGScheduler:
    def __init__(self, config: PlatformConfig):
        self.config = config

    def _has_cycle(self, graph: dict[str, list[str]], start_id: str) -> bool:
        visiting: set[str] = set()
        visited: set[str] = set()

        def dfs(node: str) -> bool:
            if node in visiting:
                return True
            if node in visited:
                return False
            visiting.add(node)
            for nxt in graph.get(node, []):
                if dfs(nxt):
                    return True
            visiting.remove(node)
            visited.add(node)
            return False

        return dfs(start_id)

    def submit_job(
        self,
        job_key: str,
        asset_id: str,
        stage: str,
        priority: int = 50,
        depends_on: list[str] | None = None,
        max_retries: int = 2,
        base_backoff_ms: int = 1000,
        simulate_failures: int = 0,
    ) -> dict[str, Any]:
        deps = list(dict.fromkeys(depends_on or []))
        if not (1 <= int(priority) <= 100):
            raise SchedulerError(400, "priority must be between 1 and 100")

        conn = get_conn(self.config.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            # Atomic idempotency check by job_key
            existing = conn.execute(
                "SELECT * FROM transcode_jobs WHERE job_key = ?", (job_key,)
            ).fetchone()
            if existing:
                conn.commit()
                out = dict(existing)
                out["depends_on"] = json.loads(out["depends_on_json"])
                out["deduplicated"] = True
                return out

            asset = conn.execute("SELECT asset_id FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
            if not asset:
                conn.rollback()
                raise SchedulerError(404, f"asset {asset_id} not found")

            # Build existing dependency graph and verify all depends_on exist
            rows = conn.execute("SELECT job_id, depends_on_json FROM transcode_jobs").fetchall()
            graph: dict[str, list[str]] = {r["job_id"]: json.loads(r["depends_on_json"]) for r in rows}

            new_job_id = f"job_{uuid.uuid4().hex[:10]}"
            for dep_id in deps:
                if dep_id == new_job_id or dep_id == job_key:
                    conn.rollback()
                    raise SchedulerError(400, f"circular dependency detected on {dep_id}")
                if dep_id not in graph:
                    conn.rollback()
                    raise SchedulerError(404, f"dependency job {dep_id} not found")

            graph[new_job_id] = deps
            if self._has_cycle(graph, new_job_id):
                conn.rollback()
                raise SchedulerError(400, "circular dependency detected in job DAG")

            now_ms = self.config.clock.now_ms()
            conn.execute(
                """
                INSERT INTO transcode_jobs (
                    job_id, job_key, asset_id, stage, priority, depends_on_json,
                    status, attempts, max_retries, base_backoff_ms, simulate_failures,
                    next_retry_at_ms, created_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?, ?, 0, ?)
                """,
                (
                    new_job_id,
                    job_key,
                    asset_id,
                    stage,
                    int(priority),
                    json.dumps(deps),
                    int(max_retries),
                    int(base_backoff_ms),
                    int(simulate_failures),
                    now_ms,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM transcode_jobs WHERE job_id = ?", (new_job_id,)).fetchone()
            out = dict(row)
            out["depends_on"] = deps
            out["deduplicated"] = False
            return out
        finally:
            conn.close()

    def add_dependency(self, job_id: str, depends_on_job_id: str) -> dict[str, Any]:
        """Allow adding a DAG edge while rejecting circular dependencies cleanly."""
        conn = get_conn(self.config.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            rows = conn.execute("SELECT job_id, depends_on_json FROM transcode_jobs").fetchall()
            graph = {r["job_id"]: json.loads(r["depends_on_json"]) for r in rows}
            if job_id not in graph or depends_on_job_id not in graph:
                conn.rollback()
                raise SchedulerError(404, "job not found")
            new_deps = list(dict.fromkeys(graph[job_id] + [depends_on_job_id]))
            graph[job_id] = new_deps
            if self._has_cycle(graph, job_id):
                conn.rollback()
                raise SchedulerError(400, f"circular dependency detected: {job_id} -> {depends_on_job_id}")
            conn.execute(
                "UPDATE transcode_jobs SET depends_on_json = ? WHERE job_id = ?",
                (json.dumps(new_deps), job_id),
            )
            conn.commit()
            return {"job_id": job_id, "depends_on": new_deps}
        finally:
            conn.close()

    def _claim_next_eligible_job(self) -> dict[str, Any] | None:
        """Atomically claim the highest-priority eligible queued job via BEGIN IMMEDIATE."""
        now_ms = self.config.clock.now_ms()
        conn = get_conn(self.config.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            completed_rows = conn.execute(
                "SELECT job_id FROM transcode_jobs WHERE status = 'completed'"
            ).fetchall()
            completed_set = {r["job_id"] for r in completed_rows}

            queued_rows = conn.execute(
                """
                SELECT * FROM transcode_jobs
                WHERE status = 'queued' AND next_retry_at_ms <= ?
                ORDER BY priority DESC, created_at_ms ASC, job_id ASC
                """,
                (now_ms,),
            ).fetchall()

            chosen = None
            for row in queued_rows:
                deps = json.loads(row["depends_on_json"] or "[]")
                if all(d in completed_set for d in deps):
                    chosen = row
                    break

            if not chosen:
                conn.commit()
                return None

            new_attempt = int(chosen["attempts"]) + 1
            cur = conn.execute(
                """
                UPDATE transcode_jobs
                SET status = 'running', attempts = ?, started_at_ms = ?
                WHERE job_id = ? AND status = 'queued'
                """,
                (new_attempt, now_ms, chosen["job_id"]),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            claimed = dict(chosen)
            claimed["attempts"] = new_attempt
            claimed["started_at_ms"] = now_ms
            return claimed
        finally:
            conn.close()

    def tick(self, max_jobs: int = 1) -> dict[str, Any]:
        executed: list[dict[str, Any]] = []
        for _ in range(max(1, int(max_jobs))):
            job = self._claim_next_eligible_job()
            if not job:
                break
            now_ms = self.config.clock.now_ms()
            attempt = int(job["attempts"])
            sim_fail = int(job["simulate_failures"])
            max_retries = int(job["max_retries"])
            base_backoff = int(job["base_backoff_ms"])

            conn = get_conn(self.config.db_path)
            try:
                conn.execute("BEGIN IMMEDIATE;")
                if attempt <= sim_fail:
                    err_msg = f"Simulated transient transcode failure on attempt {attempt}"
                    if attempt <= max_retries:
                        backoff = base_backoff * (2 ** (attempt - 1))
                        next_retry = now_ms + backoff
                        conn.execute(
                            """
                            UPDATE transcode_jobs
                            SET status = 'queued', next_retry_at_ms = ?, last_error = ?
                            WHERE job_id = ?
                            """,
                            (next_retry, err_msg, job["job_id"]),
                        )
                        outcome = "retry_scheduled"
                        detail = f"backoff_ms={backoff};next_retry_at_ms={next_retry}"
                    else:
                        conn.execute(
                            """
                            UPDATE transcode_jobs
                            SET status = 'dead_letter', finished_at_ms = ?, last_error = ?
                            WHERE job_id = ?
                            """,
                            (now_ms, err_msg, job["job_id"]),
                        )
                        outcome = "dead_letter"
                        detail = err_msg
                else:
                    conn.execute(
                        """
                        UPDATE transcode_jobs
                        SET status = 'completed', finished_at_ms = ?, last_error = NULL
                        WHERE job_id = ?
                        """,
                        (now_ms, job["job_id"]),
                    )
                    outcome = "completed"
                    detail = f"stage={job['stage']};priority={job['priority']}"

                conn.execute(
                    """
                    INSERT INTO job_audit (job_id, attempt, outcome, recorded_at_ms, detail)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (job["job_id"], attempt, outcome, now_ms, detail),
                )
                conn.commit()
            finally:
                conn.close()

            executed.append(
                {
                    "job_id": job["job_id"],
                    "job_key": job["job_key"],
                    "priority": int(job["priority"]),
                    "attempt": attempt,
                    "outcome": outcome,
                }
            )

        return {"executed_count": len(executed), "executed": executed}

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        conn = get_conn(self.config.db_path)
        try:
            row = conn.execute("SELECT * FROM transcode_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return None
            out = dict(row)
            out["depends_on"] = json.loads(out["depends_on_json"] or "[]")
            audits = conn.execute(
                "SELECT attempt, outcome, recorded_at_ms, detail FROM job_audit WHERE job_id = ? ORDER BY id ASC",
                (job_id,),
            ).fetchall()
            out["audit"] = [dict(a) for a in audits]
            return out
        finally:
            conn.close()

    def metrics(self) -> dict[str, Any]:
        conn = get_conn(self.config.db_path)
        try:
            counts = {"queued": 0, "running": 0, "completed": 0, "dead_letter": 0}
            for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM transcode_jobs GROUP BY status").fetchall():
                counts[r["status"]] = int(r["cnt"])
            audits = conn.execute(
                "SELECT job_id, attempt, outcome, recorded_at_ms FROM job_audit ORDER BY id ASC"
            ).fetchall()
            completed_runs: dict[str, int] = {}
            exec_order: list[str] = []
            for a in audits:
                if a["outcome"] == "completed":
                    exec_order.append(a["job_id"])
                    completed_runs[a["job_id"]] = completed_runs.get(a["job_id"], 0) + 1
            duplicates = sum(max(0, c - 1) for c in completed_runs.values())
            return {
                "counts": counts,
                "execution_order": exec_order,
                "total_audit_records": len(audits),
                "duplicate_executions": duplicates,
            }
        finally:
            conn.close()
