"""M1: Resumable chunked upload with per-chunk SHA-256 verification and out-of-order idempotent merge."""
from __future__ import annotations

import base64
import hashlib
import uuid
from typing import Any

from app.common.config import PlatformConfig
from app.common.db import get_conn


class UploadError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class ResumableUploadManager:
    def __init__(self, config: PlatformConfig):
        self.config = config

    def create_session(
        self,
        asset_id: str,
        title: str,
        total_chunks: int,
        expected_sha256: str,
        duration_ms: int,
        source_bitrate_kbps: int = 2500,
    ) -> dict[str, Any]:
        if total_chunks < 1:
            raise UploadError(400, "total_chunks must be >= 1")
        if len(expected_sha256.strip()) != 64:
            raise UploadError(400, "expected_sha256 must be a 64-char hex digest")

        session_id = f"ups_{uuid.uuid4().hex[:12]}"
        now_ms = self.config.clock.now_ms()
        conn = get_conn(self.config.db_path)
        try:
            conn.execute(
                """
                INSERT INTO upload_sessions (
                    session_id, asset_id, title, total_chunks, expected_sha256,
                    duration_ms, source_bitrate_kbps, status, created_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)
                """,
                (
                    session_id,
                    asset_id,
                    title,
                    total_chunks,
                    expected_sha256.strip().lower(),
                    duration_ms,
                    source_bitrate_kbps,
                    now_ms,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        return {
            "session_id": session_id,
            "asset_id": asset_id,
            "total_chunks": total_chunks,
            "status": "open",
        }

    def upload_chunk(
        self, session_id: str, chunk_index: int, data_b64: str, chunk_sha256: str
    ) -> dict[str, Any]:
        conn = get_conn(self.config.db_path)
        try:
            sess = conn.execute(
                "SELECT * FROM upload_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if not sess:
                raise UploadError(404, f"session {session_id} not found")
            if sess["status"] != "open":
                raise UploadError(409, f"session {session_id} is already {sess['status']}")
            if chunk_index < 0 or chunk_index >= int(sess["total_chunks"]):
                raise UploadError(400, f"chunk_index {chunk_index} out of range")

            try:
                raw = base64.b64decode(data_b64.encode("ascii"), validate=True)
            except Exception as exc:
                raise UploadError(400, f"invalid base64 payload: {exc}")

            actual_sha = hashlib.sha256(raw).hexdigest()
            expected_chunk_sha = chunk_sha256.strip().lower()
            if actual_sha != expected_chunk_sha:
                raise UploadError(
                    400,
                    f"chunk SHA-256 mismatch at index {chunk_index}: expected {expected_chunk_sha}, got {actual_sha}",
                )

            existing = conn.execute(
                "SELECT chunk_sha256, size_bytes FROM upload_chunks WHERE session_id = ? AND chunk_index = ?",
                (session_id, chunk_index),
            ).fetchone()
            if existing:
                if existing["chunk_sha256"] == actual_sha:
                    return {
                        "session_id": session_id,
                        "chunk_index": chunk_index,
                        "chunk_sha256": actual_sha,
                        "size_bytes": existing["size_bytes"],
                        "deduplicated": True,
                    }
                raise UploadError(
                    409, f"conflicting chunk already uploaded at index {chunk_index}"
                )

            sess_dir = self.config.chunks_dir / session_id
            sess_dir.mkdir(parents=True, exist_ok=True)
            chunk_path = sess_dir / f"chunk_{chunk_index:06d}.part"
            chunk_path.write_bytes(raw)
            now_ms = self.config.clock.now_ms()

            conn.execute(
                """
                INSERT INTO upload_chunks (
                    session_id, chunk_index, chunk_sha256, size_bytes, file_path, uploaded_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, chunk_index, actual_sha, len(raw), str(chunk_path), now_ms),
            )
            conn.commit()
            return {
                "session_id": session_id,
                "chunk_index": chunk_index,
                "chunk_sha256": actual_sha,
                "size_bytes": len(raw),
                "deduplicated": False,
            }
        finally:
            conn.close()

    def complete_session(self, session_id: str) -> dict[str, Any]:
        conn = get_conn(self.config.db_path)
        try:
            sess = conn.execute(
                "SELECT * FROM upload_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if not sess:
                raise UploadError(404, f"session {session_id} not found")

            total_chunks = int(sess["total_chunks"])
            rows = conn.execute(
                """
                SELECT chunk_index, file_path
                FROM upload_chunks
                WHERE session_id = ?
                ORDER BY chunk_index ASC
                """,
                (session_id,),
            ).fetchall()

            present = {int(r["chunk_index"]): r["file_path"] for r in rows}
            missing = [i for i in range(total_chunks) if i not in present]
            if missing:
                raise UploadError(409, f"missing chunks: {missing}")

            # Assemble strictly in ascending chunk_index order 0..total_chunks-1
            hasher = hashlib.sha256()
            merged = bytearray()
            for idx in range(total_chunks):
                with open(present[idx], "rb") as fp:
                    part_bytes = fp.read()
                hasher.update(part_bytes)
                merged.extend(part_bytes)

            final_sha = hasher.hexdigest()
            if final_sha != sess["expected_sha256"]:
                raise UploadError(
                    422,
                    f"assembled SHA-256 mismatch: expected {sess['expected_sha256']}, got {final_sha}",
                )

            asset_id = sess["asset_id"]
            out_path = self.config.assets_dir / f"{asset_id}.bin"
            out_path.write_bytes(bytes(merged))
            now_ms = self.config.clock.now_ms()

            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                "UPDATE upload_sessions SET status = 'completed' WHERE session_id = ?",
                (session_id,),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO assets (
                    asset_id, title, status, sha256, size_bytes, duration_ms, source_bitrate_kbps, created_at_ms
                ) VALUES (?, ?, 'uploaded', ?, ?, ?, ?, ?)
                """,
                (
                    asset_id,
                    sess["title"],
                    final_sha,
                    len(merged),
                    int(sess["duration_ms"]),
                    int(sess["source_bitrate_kbps"]),
                    now_ms,
                ),
            )
            conn.commit()
            return {
                "session_id": session_id,
                "asset_id": asset_id,
                "status": "uploaded",
                "sha256": final_sha,
                "size_bytes": len(merged),
                "total_chunks": total_chunks,
            }
        finally:
            conn.close()
