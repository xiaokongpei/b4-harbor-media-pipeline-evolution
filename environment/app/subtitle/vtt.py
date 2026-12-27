"""Baseline raw subtitle storage (no WebVTT timeline shifting or overlap repair yet)."""
from __future__ import annotations

from typing import Any
from app.common.config import PlatformConfig


class LegacySubtitleStore:
    def __init__(self, config: PlatformConfig):
        self.config = config

    def save_raw(self, asset_id: str, language: str, content: str) -> dict[str, Any]:
        sub_dir = self.config.hls_dir / asset_id / "subtitles"
        sub_dir.mkdir(parents=True, exist_ok=True)
        path = sub_dir / f"{language}.raw.txt"
        path.write_text(content, encoding="utf-8")
        return {"asset_id": asset_id, "language": language, "bytes": len(content.encode("utf-8"))}
