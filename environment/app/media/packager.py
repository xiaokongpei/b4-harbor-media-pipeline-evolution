"""Baseline single-bitrate static HLS packager (no ABR master playlist yet)."""
from __future__ import annotations

import math
from typing import Any

from app.common.config import PlatformConfig
from app.common.db import get_conn


class LegacyMediaPackager:
    def __init__(self, config: PlatformConfig):
        self.config = config

    def package_single(self, asset_id: str, segment_duration_s: float = 4.0) -> dict[str, Any]:
        conn = get_conn(self.config.db_path)
        try:
            asset = conn.execute("SELECT * FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
            if not asset:
                raise KeyError(f"Asset {asset_id} not found")
            total_s = max(1.0, float(asset["duration_ms"]) / 1000.0)
            seg_count = max(1, math.ceil(total_s / segment_duration_s))
            out_dir = self.config.hls_dir / asset_id / "legacy"
            out_dir.mkdir(parents=True, exist_ok=True)

            lines = [
                "#EXTM3U",
                "#EXT-X-VERSION:3",
                f"#EXT-X-TARGETDURATION:{math.ceil(segment_duration_s)}",
                "#EXT-X-MEDIA-SEQUENCE:0",
            ]
            rem = total_s
            for i in range(seg_count):
                dur = min(segment_duration_s, rem)
                rem = max(0.0, rem - dur)
                lines.append(f"#EXTINF:{dur:.3f},")
                lines.append(f"seg_{i:04d}.ts")
            lines.append("#EXT-X-ENDLIST")

            pl_path = out_dir / "index.m3u8"
            pl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return {
                "asset_id": asset_id,
                "profile": "legacy",
                "segment_count": seg_count,
                "playlist_path": str(pl_path),
            }
        finally:
            conn.close()
