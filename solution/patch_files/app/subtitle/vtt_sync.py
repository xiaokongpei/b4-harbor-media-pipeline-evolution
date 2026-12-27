"""M3: WebVTT subtitle timeline offset synchronization, overlap repair, and HLS attachment."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.common.config import PlatformConfig
from app.common.db import get_conn
from app.media.abr_packager import ABRPackager

TIMING_RE = re.compile(
    r"^\s*(?:(\d{2,}):)?(\d{2}):(\d{2})\.(\d{3})\s*-->\s*(?:(\d{2,}):)?(\d{2}):(\d{2})\.(\d{3})(?:\s+.*)?$"
)


class SubtitleError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass
class VttCue:
    start_ms: int
    end_ms: int
    text: str


def _to_ms(h: str | None, m: str, s: str, ms: str) -> int:
    hours = int(h) if h is not None else 0
    return ((hours * 3600) + (int(m) * 60) + int(s)) * 1000 + int(ms)


def format_vtt_ts(total_ms: int) -> str:
    clamped = max(0, int(total_ms))
    hours, rem = divmod(clamped, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{mins:02d}:{secs:02d}.{ms:03d}"


def parse_webvtt(vtt_content: str) -> list[VttCue]:
    text = vtt_content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text.startswith("WEBVTT"):
        raise SubtitleError(400, "Malformed WebVTT: missing WEBVTT header")

    blocks = re.split(r"\n{2,}", text)
    cues: list[VttCue] = []
    for block in blocks[1:]:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        if lines[0].startswith("NOTE"):
            continue
        timing_idx = 0
        m = TIMING_RE.match(lines[0])
        if not m and len(lines) >= 2:
            timing_idx = 1
            m = TIMING_RE.match(lines[1])
        if not m:
            raise SubtitleError(400, f"Malformed WebVTT cue timing block: {lines[0]}")
        g = m.groups()
        start_ms = _to_ms(g[0], g[1], g[2], g[3])
        end_ms = _to_ms(g[4], g[5], g[6], g[7])
        if end_ms <= start_ms:
            raise SubtitleError(400, f"Invalid WebVTT cue where end <= start: {lines[timing_idx]}")
        payload = "\n".join(lines[timing_idx + 1 :]).strip()
        if not payload:
            raise SubtitleError(400, "Malformed WebVTT cue missing caption text")
        cues.append(VttCue(start_ms=start_ms, end_ms=end_ms, text=payload))

    if not cues:
        raise SubtitleError(400, "WebVTT contains zero valid cues")
    return cues


def normalize_and_sync_cues(cues: list[VttCue], offset_ms: int) -> tuple[list[VttCue], int, int]:
    """Shift cues by offset_ms, clamp negative starts to 0, drop <=0 ends, and repair overlaps."""
    shifted: list[VttCue] = []
    dropped = 0
    for c in cues:
        new_start = c.start_ms + offset_ms
        new_end = c.end_ms + offset_ms
        if new_end <= 0:
            dropped += 1
            continue
        if new_start < 0:
            new_start = 0
        if new_end <= new_start:
            dropped += 1
            continue
        shifted.append(VttCue(start_ms=new_start, end_ms=new_end, text=c.text))

    shifted.sort(key=lambda x: (x.start_ms, x.end_ms))

    repaired_overlaps = 0
    cleaned: list[VttCue] = []
    for cue in shifted:
        if cleaned and cleaned[-1].end_ms > cue.start_ms:
            repaired_overlaps += 1
            trimmed_end = min(cleaned[-1].end_ms, cue.start_ms)
            if trimmed_end > cleaned[-1].start_ms:
                cleaned[-1] = VttCue(
                    start_ms=cleaned[-1].start_ms, end_ms=trimmed_end, text=cleaned[-1].text
                )
            else:
                # Previous cue collapsed completely at identical start; drop zero-length remnant
                cleaned.pop()
        cleaned.append(cue)

    return cleaned, dropped, repaired_overlaps


def render_webvtt(cues: list[VttCue]) -> str:
    out = ["WEBVTT", ""]
    for cue in cues:
        out.append(f"{format_vtt_ts(cue.start_ms)} --> {format_vtt_ts(cue.end_ms)}")
        out.append(cue.text)
        out.append("")
    return "\n".join(out)


class SubtitleSyncService:
    def __init__(self, config: PlatformConfig, packager: ABRPackager):
        self.config = config
        self.packager = packager

    def sync_subtitle(
        self,
        asset_id: str,
        language: str,
        label: str,
        vtt_content: str,
        offset_ms: int = 0,
        default: bool = False,
    ) -> dict[str, Any]:
        conn = get_conn(self.config.db_path)
        try:
            asset = conn.execute("SELECT asset_id FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
            if not asset:
                raise SubtitleError(404, f"asset {asset_id} not found")
        finally:
            conn.close()

        parsed = parse_webvtt(vtt_content)
        synced, dropped, overlaps_repaired = normalize_and_sync_cues(parsed, int(offset_ms))
        rendered = render_webvtt(synced)

        sub_dir = self.config.hls_dir / asset_id / "subtitles"
        sub_dir.mkdir(parents=True, exist_ok=True)
        vtt_path = sub_dir / f"{language}.vtt"
        vtt_path.write_text(rendered, encoding="utf-8")

        conn = get_conn(self.config.db_path)
        try:
            if default:
                conn.execute("UPDATE subtitles SET is_default = 0 WHERE asset_id = ?", (asset_id,))
            conn.execute(
                """
                INSERT OR REPLACE INTO subtitles (
                    asset_id, language, label, is_default, offset_ms, cue_count, vtt_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (asset_id, language, label, 1 if default else 0, int(offset_ms), len(synced), str(vtt_path)),
            )
            conn.commit()
        finally:
            conn.close()

        # Re-link subtitles into master.m3u8 if ABR packaging already exists
        master_path = self.packager.regenerate_master_playlist(asset_id)

        return {
            "asset_id": asset_id,
            "language": language,
            "label": label,
            "default": default,
            "offset_ms": int(offset_ms),
            "cue_count": len(synced),
            "dropped_cues": dropped,
            "overlaps_repaired": overlaps_repaired,
            "vtt_path": str(vtt_path),
            "master_updated": bool(master_path),
        }
