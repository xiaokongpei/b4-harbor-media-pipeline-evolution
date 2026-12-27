"""Baseline single-shot asset upload service."""
from __future__ import annotations

import base64
import hashlib
from typing import Any

from app.common.config import PlatformConfig
from app.common.db import get_conn


class LegacyUploadService:
    def __init__(self, config: PlatformConfig):
        self.config = config

    def upload_whole_asset(
        self,
        asset_id: str,
        title: str,
        data_b64: str,
        duration_ms: int,
        source_bitrate_kbps: int = 2500,
    ) -> dict[str, Any]:
        raw = base64.b64decode(data_b64.encode("ascii"))
        digest = hashlib.sha256(raw).hexdigest()
        (self.config.assets_dir / f"{asset_id}.bin").write_bytes(raw)
        now_ms = self.config.clock.now_ms()

        conn = get_conn(self.config.db_path)
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO assets (
                    asset_id, title, status, sha256, size_bytes, duration_ms, source_bitrate_kbps, created_at_ms
                ) VALUES (?, ?, 'uploaded', ?, ?, ?, ?, ?)
                """,
                (asset_id, title, digest, len(raw), duration_ms, source_bitrate_kbps, now_ms),
            )
            conn.commit()
        finally:
            conn.close()

        return {
            "asset_id": asset_id,
            "title": title,
            "status": "uploaded",
            "sha256": digest,
            "size_bytes": len(raw),
            "duration_ms": duration_ms,
        }

    def get_asset(self, asset_id: str) -> dict[str, Any] | None:
        conn = get_conn(self.config.db_path)
        try:
            row = conn.execute("SELECT * FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()
