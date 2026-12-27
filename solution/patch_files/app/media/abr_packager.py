"""M2: Adaptive Multi-Bitrate (ABR) RFC 8216 HLS Master & Media Playlist packager."""
from __future__ import annotations

import math
from typing import Any

from app.common.config import PlatformConfig
from app.common.db import get_conn

DEFAULT_RENDITIONS = [
    {"profile": "1080p", "bandwidth": 5_000_000, "resolution": "1920x1080", "codecs": "avc1.640028,mp4a.40.2"},
    {"profile": "720p", "bandwidth": 2_800_000, "resolution": "1280x720", "codecs": "avc1.4d401f,mp4a.40.2"},
    {"profile": "480p", "bandwidth": 1_400_000, "resolution": "854x480", "codecs": "avc1.42e01e,mp4a.40.2"},
]


class PackagerError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class ABRPackager:
    def __init__(self, config: PlatformConfig):
        self.config = config

    def package_abr(
        self,
        asset_id: str,
        renditions: list[dict[str, Any]] | None = None,
        segment_durations_s: list[float] | None = None,
    ) -> dict[str, Any]:
        conn = get_conn(self.config.db_path)
        try:
            asset = conn.execute("SELECT * FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
            if not asset:
                raise PackagerError(404, f"asset {asset_id} not found")
            if asset["status"] not in ("uploaded", "ready"):
                raise PackagerError(409, f"asset {asset_id} status is {asset['status']}, not ready")

            ladder = list(renditions) if renditions else list(DEFAULT_RENDITIONS)
            if not ladder:
                raise PackagerError(400, "renditions cannot be empty")

            if segment_durations_s:
                segs = [float(d) for d in segment_durations_s]
                if any(d <= 0 for d in segs):
                    raise PackagerError(400, "all segment durations must be > 0")
            else:
                total_s = max(1.0, float(asset["duration_ms"]) / 1000.0)
                segs = []
                rem = total_s
                while rem > 1e-6:
                    d = min(4.0, rem)
                    segs.append(round(d, 3))
                    rem = max(0.0, rem - d)

            # RFC 8216: EXT-X-TARGETDURATION MUST be an integer >= ceil(max segment duration)
            target_duration_s = int(math.ceil(max(segs)))

            # Sort ladder from highest to lowest bandwidth deterministically
            ladder_sorted = sorted(
                ladder, key=lambda r: (-int(r["bandwidth"]), str(r["profile"]))
            )

            asset_hls_dir = self.config.hls_dir / asset_id
            asset_hls_dir.mkdir(parents=True, exist_ok=True)

            conn.execute("DELETE FROM renditions WHERE asset_id = ?", (asset_id,))
            written_profiles = []
            for r in ladder_sorted:
                profile = str(r["profile"])
                bw = int(r["bandwidth"])
                res = str(r["resolution"])
                codecs = str(r.get("codecs") or "avc1.4d401f,mp4a.40.2")

                prof_dir = asset_hls_dir / profile
                prof_dir.mkdir(parents=True, exist_ok=True)
                media_lines = [
                    "#EXTM3U",
                    "#EXT-X-VERSION:3",
                    f"#EXT-X-TARGETDURATION:{target_duration_s}",
                    "#EXT-X-MEDIA-SEQUENCE:0",
                ]
                for idx, dur in enumerate(segs):
                    media_lines.append(f"#EXTINF:{dur:.3f},")
                    media_lines.append(f"seg_{idx:04d}.ts")
                media_lines.append("#EXT-X-ENDLIST")

                pl_path = prof_dir / "index.m3u8"
                pl_path.write_text("\n".join(media_lines) + "\n", encoding="utf-8")

                conn.execute(
                    """
                    INSERT INTO renditions (
                        asset_id, profile, bandwidth, resolution, codecs,
                        playlist_path, target_duration_s, segment_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (asset_id, profile, bw, res, codecs, str(pl_path), target_duration_s, len(segs)),
                )
                written_profiles.append(profile)

            conn.execute("UPDATE assets SET status = 'ready' WHERE asset_id = ?", (asset_id,))
            conn.commit()
        finally:
            conn.close()

        master_path = self.regenerate_master_playlist(asset_id)
        return {
            "asset_id": asset_id,
            "status": "ready",
            "profiles": written_profiles,
            "target_duration_s": target_duration_s,
            "segment_count": len(segs),
            "master_playlist_path": str(master_path),
        }

    def regenerate_master_playlist(self, asset_id: str) -> str:
        """Render master.m3u8 combining all packaged renditions and synced subtitle tracks."""
        conn = get_conn(self.config.db_path)
        try:
            rends = conn.execute(
                """
                SELECT profile, bandwidth, resolution, codecs
                FROM renditions
                WHERE asset_id = ?
                ORDER BY bandwidth DESC, profile ASC
                """,
                (asset_id,),
            ).fetchall()
            if not rends:
                return ""
            subs = conn.execute(
                """
                SELECT language, label, is_default
                FROM subtitles
                WHERE asset_id = ?
                ORDER BY is_default DESC, language ASC
                """,
                (asset_id,),
            ).fetchall()
        finally:
            conn.close()

        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            "#EXT-X-INDEPENDENT-SEGMENTS",
        ]
        has_subs = len(subs) > 0
        for s in subs:
            default_flag = "YES" if int(s["is_default"]) else "NO"
            lines.append(
                f'#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="{s["label"]}",'
                f'LANGUAGE="{s["language"]}",DEFAULT={default_flag},AUTOSELECT=YES,'
                f'URI="subtitles/{s["language"]}.vtt"'
            )

        for r in rends:
            stream_inf = (
                f'#EXT-X-STREAM-INF:BANDWIDTH={int(r["bandwidth"])},'
                f'RESOLUTION={r["resolution"]},CODECS="{r["codecs"]}"'
            )
            if has_subs:
                stream_inf += ',SUBTITLES="subs"'
            lines.append(stream_inf)
            lines.append(f'{r["profile"]}/index.m3u8')

        master_path = self.config.hls_dir / asset_id / "master.m3u8"
        master_path.parent.mkdir(parents=True, exist_ok=True)
        master_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(master_path)
