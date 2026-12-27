"""36 black-box Harbor grading tests: 12 legacy regressions (T01-T12) + 24 M1-M4 evolution tests (T13-T36)."""
from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
import httpx
import pytest

from app.api.main import create_app
from app.common.config import PlatformConfig, VirtualClock
from app.common.db import seed_assets


@pytest.fixture()
def app_ctx(tmp_path):
    cfg = PlatformConfig(data_dir=tmp_path, clock=VirtualClock(1_735_300_000_000))
    seed_assets(cfg)
    app = create_app(cfg)
    return app, cfg


def _req(app, method: str, path: str, payload: dict | None = None) -> httpx.Response:
    async def _do():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://media.local") as c:
            return await c.request(method, path, json=payload)

    return asyncio.run(_do())


def _b64_and_sha(raw: bytes) -> tuple[str, str]:
    return base64.b64encode(raw).decode("ascii"), hashlib.sha256(raw).hexdigest()


# =============================================================================
# Legacy Business Regressions (T01 - T12)
# =============================================================================

def test_01_legacy_health_endpoint(app_ctx):
    app, _ = app_ctx
    r = _req(app, "GET", "/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_02_legacy_seeded_asset_01_readable(app_ctx):
    app, _ = app_ctx
    r = _req(app, "GET", "/v1/assets/asset_seed_01")
    assert r.status_code == 200 and r.json()["duration_ms"] == 12000


def test_03_legacy_seeded_asset_02_readable(app_ctx):
    app, _ = app_ctx
    r = _req(app, "GET", "/v1/assets/asset_seed_02")
    assert r.status_code == 200 and r.json()["duration_ms"] == 16500


def test_04_legacy_missing_asset_returns_404(app_ctx):
    app, _ = app_ctx
    r = _req(app, "GET", "/v1/assets/does_not_exist")
    assert r.status_code == 404


def test_05_legacy_whole_asset_upload_stores_sha256_and_bytes(app_ctx):
    app, cfg = app_ctx
    raw = b"LEGACY_VIDEO_STREAM_PAYLOAD_98765"
    b64, sha = _b64_and_sha(raw)
    r = _req(
        app,
        "POST",
        "/v1/assets",
        {
            "asset_id": "asset_leg_05",
            "title": "Legacy Clip 05",
            "data_b64": b64,
            "duration_ms": 9500,
        },
    )
    assert r.status_code == 200 and r.json()["sha256"] == sha
    assert (cfg.assets_dir / "asset_leg_05.bin").read_bytes() == raw


def test_06_legacy_single_rendition_package(app_ctx):
    app, _ = app_ctx
    r = _req(app, "POST", "/v1/assets/asset_seed_01/package", {"segment_duration_s": 4.0})
    assert r.status_code == 200 and r.json()["segment_count"] == 3


def test_07_legacy_playlist_served_with_hls_directives(app_ctx):
    app, _ = app_ctx
    _req(app, "POST", "/v1/assets/asset_seed_01/package", {"segment_duration_s": 4.0})
    r = _req(app, "GET", "/v1/assets/asset_seed_01/hls/legacy/index.m3u8")
    assert r.status_code == 200
    assert "#EXTM3U" in r.text and "#EXT-X-ENDLIST" in r.text


def test_08_legacy_package_missing_asset_404(app_ctx):
    app, _ = app_ctx
    r = _req(app, "POST", "/v1/assets/unknown_99/package", {"segment_duration_s": 4.0})
    assert r.status_code == 404


def test_09_legacy_raw_subtitle_save(app_ctx):
    app, cfg = app_ctx
    r = _req(app, "POST", "/v1/assets/asset_seed_01/subtitles/raw", {"language": "en", "content": "hello captions"})
    assert r.status_code == 200 and r.json()["bytes"] == 14
    assert (cfg.hls_dir / "asset_seed_01/subtitles/en.raw.txt").exists()


def test_10_legacy_job_enqueue_and_get(app_ctx):
    app, _ = app_ctx
    r = _req(app, "POST", "/v1/jobs", {"asset_id": "asset_seed_01", "stage": "transcode"})
    assert r.status_code == 200
    jid = r.json()["job_id"]
    r2 = _req(app, "GET", f"/v1/jobs/{jid}")
    assert r2.status_code == 200 and r2.json()["status"] == "queued"


def test_11_legacy_job_fifo_executes_to_completed(app_ctx):
    app, _ = app_ctx
    jid = _req(app, "POST", "/v1/jobs", {"asset_id": "asset_seed_01"}).json()["job_id"]
    run = _req(app, "POST", "/v1/scheduler/run-once").json()
    assert run["executed"] == jid and run["status"] == "completed"


def test_12_legacy_job_missing_asset_404(app_ctx):
    app, _ = app_ctx
    r = _req(app, "POST", "/v1/jobs", {"asset_id": "missing_asset"})
    assert r.status_code == 404


# =============================================================================
# M1: Resumable Chunked Upload, SHA-256 Integrity & Idempotent Merge (T13 - T18)
# =============================================================================

def test_13_m1_resumable_session_and_inorder_complete(app_ctx):
    app, cfg = app_ctx
    chunks = [b"FRAME_HEADER_000|", b"FRAME_BODY_001|", b"FRAME_TRAILER_002"]
    full = b"".join(chunks)
    full_sha = hashlib.sha256(full).hexdigest()

    r_sess = _req(
        app,
        "POST",
        "/v1/uploads/sessions",
        {
            "asset_id": "asset_m1_inorder",
            "title": "In-Order Upload",
            "total_chunks": len(chunks),
            "expected_sha256": full_sha,
            "duration_ms": 14000,
        },
    )
    assert r_sess.status_code == 200
    sid = r_sess.json()["session_id"]
    assert r_sess.json()["status"] == "open"

    for idx, ch in enumerate(chunks):
        b64, csha = _b64_and_sha(ch)
        rc = _req(app, "PUT", f"/v1/uploads/{sid}/chunks/{idx}", {"data_b64": b64, "chunk_sha256": csha})
        assert rc.status_code == 200 and rc.json()["deduplicated"] is False

    r_done = _req(app, "POST", f"/v1/uploads/{sid}/complete")
    assert r_done.status_code == 200
    assert r_done.json()["sha256"] == full_sha
    assert r_done.json()["size_bytes"] == len(full)
    assert (cfg.assets_dir / "asset_m1_inorder.bin").read_bytes() == full

    r_asset = _req(app, "GET", "/v1/assets/asset_m1_inorder")
    assert r_asset.status_code == 200 and r_asset.json()["status"] == "uploaded"


def test_14_m1_out_of_order_chunks_assemble_strictly_by_index(app_ctx):
    app, cfg = app_ctx
    chunks = [b"CHUNK_ZERO::", b"CHUNK_ONE::", b"CHUNK_TWO::", b"CHUNK_THREE!"]
    full = b"".join(chunks)
    full_sha = hashlib.sha256(full).hexdigest()

    r_sess = _req(
        app,
        "POST",
        "/v1/uploads/sessions",
        {
            "asset_id": "asset_m1_ooo",
            "title": "Out Of Order Clip",
            "total_chunks": 4,
            "expected_sha256": full_sha,
            "duration_ms": 10000,
        },
    )
    assert r_sess.status_code == 200
    sid = r_sess.json()["session_id"]

    # Intentionally deliver chunks out of order: 2, 0, 3, 1
    for idx in [2, 0, 3, 1]:
        b64, csha = _b64_and_sha(chunks[idx])
        rc = _req(app, "PUT", f"/v1/uploads/{sid}/chunks/{idx}", {"data_b64": b64, "chunk_sha256": csha})
        assert rc.status_code == 200

    r_done = _req(app, "POST", f"/v1/uploads/{sid}/complete")
    assert r_done.status_code == 200
    assert (cfg.assets_dir / "asset_m1_ooo.bin").read_bytes() == full
    assert r_done.json()["sha256"] == full_sha


def test_15_m1_chunk_upload_idempotent_dedup_and_conflict_409(app_ctx):
    app, _ = app_ctx
    c0 = b"IDEMPOTENT_CHUNK_DATA_00"
    c1 = b"IDEMPOTENT_CHUNK_DATA_01"
    full_sha = hashlib.sha256(c0 + c1).hexdigest()
    r_sess = _req(
        app,
        "POST",
        "/v1/uploads/sessions",
        {
            "asset_id": "asset_m1_dedup",
            "title": "Dedup Clip",
            "total_chunks": 2,
            "expected_sha256": full_sha,
            "duration_ms": 8000,
        },
    )
    assert r_sess.status_code == 200
    sid = r_sess.json()["session_id"]

    b64_0, sha_0 = _b64_and_sha(c0)
    r1 = _req(app, "PUT", f"/v1/uploads/{sid}/chunks/0", {"data_b64": b64_0, "chunk_sha256": sha_0})
    assert r1.status_code == 200 and r1.json()["deduplicated"] is False

    # Identical retry succeeds idempotently with deduplicated=True
    r2 = _req(app, "PUT", f"/v1/uploads/{sid}/chunks/0", {"data_b64": b64_0, "chunk_sha256": sha_0})
    assert r2.status_code == 200 and r2.json()["deduplicated"] is True

    # Conflicting bytes for the same chunk_index MUST be rejected with 409
    b64_bad, sha_bad = _b64_and_sha(b"DIFFERENT_PAYLOAD_AT_INDEX_0")
    r_conflict = _req(app, "PUT", f"/v1/uploads/{sid}/chunks/0", {"data_b64": b64_bad, "chunk_sha256": sha_bad})
    assert r_conflict.status_code == 409


def test_16_m1_bad_chunk_sha256_rejected_400(app_ctx):
    app, _ = app_ctx
    raw = b"CORRUPTED_IN_TRANSIT_CHUNK"
    b64, real_sha = _b64_and_sha(raw)
    r_sess = _req(
        app,
        "POST",
        "/v1/uploads/sessions",
        {
            "asset_id": "asset_m1_badchunk",
            "title": "Corrupt Chunk Test",
            "total_chunks": 1,
            "expected_sha256": real_sha,
            "duration_ms": 4000,
        },
    )
    assert r_sess.status_code == 200
    sid = r_sess.json()["session_id"]

    wrong_sha = "0" * 64
    r_bad = _req(app, "PUT", f"/v1/uploads/{sid}/chunks/0", {"data_b64": b64, "chunk_sha256": wrong_sha})
    assert r_bad.status_code == 400


def test_17_m1_missing_chunk_complete_returns_409(app_ctx):
    app, _ = app_ctx
    c0, c1, c2 = b"AAA", b"BBB", b"CCC"
    full_sha = hashlib.sha256(c0 + c1 + c2).hexdigest()
    r_sess = _req(
        app,
        "POST",
        "/v1/uploads/sessions",
        {
            "asset_id": "asset_m1_missing",
            "title": "Missing Chunk Test",
            "total_chunks": 3,
            "expected_sha256": full_sha,
            "duration_ms": 6000,
        },
    )
    assert r_sess.status_code == 200
    sid = r_sess.json()["session_id"]

    for idx, ch in [(0, c0), (2, c2)]:
        b64, sha = _b64_and_sha(ch)
        assert _req(app, "PUT", f"/v1/uploads/{sid}/chunks/{idx}", {"data_b64": b64, "chunk_sha256": sha}).status_code == 200

    r_done = _req(app, "POST", f"/v1/uploads/{sid}/complete")
    assert r_done.status_code == 409
    assert "1" in r_done.json()["detail"]


def test_18_m1_final_assembled_sha256_mismatch_returns_422(app_ctx):
    app, _ = app_ctx
    c0, c1 = b"VALID_PART_A", b"VALID_PART_B"
    bogus_final_sha = "f" * 64
    r_sess = _req(
        app,
        "POST",
        "/v1/uploads/sessions",
        {
            "asset_id": "asset_m1_mismatch",
            "title": "Final Hash Mismatch",
            "total_chunks": 2,
            "expected_sha256": bogus_final_sha,
            "duration_ms": 6000,
        },
    )
    assert r_sess.status_code == 200
    sid = r_sess.json()["session_id"]

    for idx, ch in enumerate([c0, c1]):
        b64, sha = _b64_and_sha(ch)
        assert _req(app, "PUT", f"/v1/uploads/{sid}/chunks/{idx}", {"data_b64": b64, "chunk_sha256": sha}).status_code == 200

    r_done = _req(app, "POST", f"/v1/uploads/{sid}/complete")
    assert r_done.status_code == 422


# =============================================================================
# M2: Adaptive Multi-Bitrate (ABR) HLS Packaging (T19 - T24)
# =============================================================================

def test_19_m2_abr_package_default_three_renditions_master_and_media(app_ctx):
    app, _ = app_ctx
    r = _req(app, "POST", "/v1/assets/asset_seed_01/abr-package", {})
    assert r.status_code == 200
    body = r.json()
    assert body["profiles"] == ["1080p", "720p", "480p"]
    assert body["status"] == "ready"

    rm = _req(app, "GET", "/v1/assets/asset_seed_01/hls/master.m3u8")
    assert rm.status_code == 200
    assert "mpegurl" in rm.headers["content-type"].lower()
    assert "#EXTM3U" in rm.text
    assert "#EXT-X-VERSION:3" in rm.text
    assert "#EXT-X-INDEPENDENT-SEGMENTS" in rm.text
    for prof in ["1080p", "720p", "480p"]:
        assert f"{prof}/index.m3u8" in rm.text
        rp = _req(app, "GET", f"/v1/assets/asset_seed_01/hls/{prof}/index.m3u8")
        assert rp.status_code == 200 and "#EXTM3U" in rp.text


def test_20_m2_targetduration_rfc8216_ceil_invariant(app_ctx):
    app, _ = app_ctx
    r = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/abr-package",
        {"segment_durations_s": [4.1, 5.25, 3.9]},
    )
    assert r.status_code == 200
    assert r.json()["target_duration_s"] == 6

    for prof in ["1080p", "720p", "480p"]:
        rp = _req(app, "GET", f"/v1/assets/asset_seed_01/hls/{prof}/index.m3u8")
        assert rp.status_code == 200
        m = re.search(r"#EXT-X-TARGETDURATION:(\d+)", rp.text)
        assert m is not None and int(m.group(1)) == 6


def test_21_m2_master_playlist_sorted_bandwidth_descending_with_codecs(app_ctx):
    app, _ = app_ctx
    custom_ladder = [
        {"profile": "360p", "bandwidth": 800_000, "resolution": "640x360", "codecs": "avc1.42e01e,mp4a.40.2"},
        {"profile": "1080p", "bandwidth": 6_200_000, "resolution": "1920x1080", "codecs": "avc1.640028,mp4a.40.2"},
        {"profile": "720p", "bandwidth": 3_100_000, "resolution": "1280x720", "codecs": "avc1.4d401f,mp4a.40.2"},
    ]
    r = _req(app, "POST", "/v1/assets/asset_seed_02/abr-package", {"renditions": custom_ladder})
    assert r.status_code == 200
    assert r.json()["profiles"] == ["1080p", "720p", "360p"]

    rm = _req(app, "GET", "/v1/assets/asset_seed_02/hls/master.m3u8")
    assert rm.status_code == 200
    stream_lines = [ln for ln in rm.text.splitlines() if ln.startswith("#EXT-X-STREAM-INF:")]
    assert len(stream_lines) == 3
    bws = [int(re.search(r"BANDWIDTH=(\d+)", ln).group(1)) for ln in stream_lines]
    assert bws == [6_200_000, 3_100_000, 800_000]
    for ln in stream_lines:
        assert "RESOLUTION=" in ln and 'CODECS="' in ln


def test_22_m2_media_playlist_has_exact_extinf_segments_and_endlist(app_ctx):
    app, _ = app_ctx
    r = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/abr-package",
        {"segment_durations_s": [2.5, 4.0, 3.125]},
    )
    assert r.status_code == 200 and r.json()["segment_count"] == 3

    rp = _req(app, "GET", "/v1/assets/asset_seed_01/hls/720p/index.m3u8")
    assert rp.status_code == 200
    text = rp.text
    assert "#EXT-X-MEDIA-SEQUENCE:0" in text
    assert "#EXTINF:2.500,\nseg_0000.ts" in text
    assert "#EXTINF:4.000,\nseg_0001.ts" in text
    assert "#EXTINF:3.125,\nseg_0002.ts" in text
    assert text.strip().endswith("#EXT-X-ENDLIST")


def test_23_m2_end_to_end_chunk_upload_into_abr_packaging(app_ctx):
    app, _ = app_ctx
    c0, c1 = b"E2E_GOP_00_", b"E2E_GOP_01_"
    full_sha = hashlib.sha256(c0 + c1).hexdigest()

    sid = _req(
        app,
        "POST",
        "/v1/uploads/sessions",
        {
            "asset_id": "asset_e2e_m1_m2",
            "title": "E2E Pipeline Clip",
            "total_chunks": 2,
            "expected_sha256": full_sha,
            "duration_ms": 11000,
        },
    ).json()["session_id"]
    for idx, ch in [(1, c1), (0, c0)]:
        b64, sha = _b64_and_sha(ch)
        assert _req(app, "PUT", f"/v1/uploads/{sid}/chunks/{idx}", {"data_b64": b64, "chunk_sha256": sha}).status_code == 200
    assert _req(app, "POST", f"/v1/uploads/{sid}/complete").status_code == 200

    rp = _req(app, "POST", "/v1/assets/asset_e2e_m1_m2/abr-package", {"segment_durations_s": [4.0, 4.0, 3.0]})
    assert rp.status_code == 200 and rp.json()["target_duration_s"] == 4
    asset = _req(app, "GET", "/v1/assets/asset_e2e_m1_m2").json()
    assert asset["status"] == "ready"


def test_24_m2_invalid_segment_durations_and_missing_asset_rejected(app_ctx):
    app, _ = app_ctx
    # Confirm endpoint exists on valid asset first (ensures baseline fails)
    ok = _req(app, "POST", "/v1/assets/asset_seed_01/abr-package", {"segment_durations_s": [4.0]})
    assert ok.status_code == 200

    bad_seg = _req(app, "POST", "/v1/assets/asset_seed_01/abr-package", {"segment_durations_s": [4.0, -1.0]})
    assert bad_seg.status_code == 400

    missing = _req(app, "POST", "/v1/assets/nonexistent_asset/abr-package", {})
    assert missing.status_code == 404 and "not found" in missing.json()["detail"].lower()


# =============================================================================
# M3: WebVTT Subtitle Timeline Sync, Overlap Repair & HLS Attachment (T25 - T30)
# =============================================================================

SAMPLE_VTT = """WEBVTT

00:00:01.000 --> 00:00:03.500
Welcome to the keynote.

00:00:05.000 --> 00:00:08.000
Streaming live in ABR HLS.
"""


def _parse_timing_pairs(vtt_text: str) -> list[tuple[str, str]]:
    return re.findall(r"(\d{2}:\d{2}:\d{2}\.\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}\.\d{3})", vtt_text)


def _ts_to_ms(ts: str) -> int:
    h, m, rest = ts.split(":")
    s, ms = rest.split(".")
    return ((int(h) * 3600) + (int(m) * 60) + int(s)) * 1000 + int(ms)


def test_25_m3_webvtt_positive_offset_sync_and_serving(app_ctx):
    app, _ = app_ctx
    r = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {
            "language": "en",
            "label": "English",
            "vtt_content": SAMPLE_VTT,
            "offset_ms": 1500,
            "default": True,
        },
    )
    assert r.status_code == 200
    assert r.json()["cue_count"] == 2 and r.json()["dropped_cues"] == 0

    rv = _req(app, "GET", "/v1/assets/asset_seed_01/hls/subtitles/en.vtt")
    assert rv.status_code == 200
    assert "text/vtt" in rv.headers["content-type"].lower()
    assert rv.text.startswith("WEBVTT")
    pairs = _parse_timing_pairs(rv.text)
    assert pairs == [
        ("00:00:02.500", "00:00:05.000"),
        ("00:00:06.500", "00:00:09.500"),
    ]


def test_26_m3_webvtt_negative_offset_clamps_start_to_zero(app_ctx):
    app, _ = app_ctx
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nClamped intro caption\n"
    r = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {
            "language": "en",
            "label": "English",
            "vtt_content": vtt,
            "offset_ms": -2000,
        },
    )
    assert r.status_code == 200 and r.json()["cue_count"] == 1
    rv = _req(app, "GET", "/v1/assets/asset_seed_01/hls/subtitles/en.vtt")
    assert rv.status_code == 200
    assert "-" not in rv.text.replace("-->", "")
    assert _parse_timing_pairs(rv.text) == [("00:00:00.000", "00:00:02.000")]


def test_27_m3_webvtt_negative_offset_drops_nonpositive_end_cues(app_ctx):
    app, _ = app_ctx
    vtt = (
        "WEBVTT\n\n"
        "00:00:00.500 --> 00:00:01.500\nShould be dropped\n\n"
        "00:00:03.000 --> 00:00:05.000\nRemains visible\n"
    )
    r = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {
            "language": "en",
            "label": "English",
            "vtt_content": vtt,
            "offset_ms": -2000,
        },
    )
    assert r.status_code == 200
    assert r.json()["dropped_cues"] == 1 and r.json()["cue_count"] == 1
    rv = _req(app, "GET", "/v1/assets/asset_seed_01/hls/subtitles/en.vtt")
    assert rv.status_code == 200
    assert "Should be dropped" not in rv.text
    assert "Remains visible" in rv.text
    assert _parse_timing_pairs(rv.text) == [("00:00:01.000", "00:00:03.000")]


def test_28_m3_webvtt_overlap_repair_monotonic_non_overlapping(app_ctx):
    app, _ = app_ctx
    overlapping_vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:05.000\nFirst overlapping line\n\n"
        "00:00:03.000 --> 00:00:07.000\nSecond overlapping line\n\n"
        "00:00:02.000 --> 00:00:04.000\nOut of order middle line\n"
    )
    r = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {
            "language": "en",
            "label": "English",
            "vtt_content": overlapping_vtt,
            "offset_ms": 0,
        },
    )
    assert r.status_code == 200 and r.json()["overlaps_repaired"] >= 2

    rv = _req(app, "GET", "/v1/assets/asset_seed_01/hls/subtitles/en.vtt")
    assert rv.status_code == 200
    pairs = [(_ts_to_ms(a), _ts_to_ms(b)) for a, b in _parse_timing_pairs(rv.text)]
    assert len(pairs) == 3
    for i, (s, e) in enumerate(pairs):
        assert s < e, f"cue {i} has non-positive duration: {(s, e)}"
        if i > 0:
            assert pairs[i - 1][1] <= s, f"overlap persists between {pairs[i-1]} and {(s, e)}"


def test_29_m3_subtitles_auto_linked_into_abr_master_playlist(app_ctx):
    app, _ = app_ctx
    assert _req(app, "POST", "/v1/assets/asset_seed_01/abr-package", {}).status_code == 200

    r_en = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {"language": "en", "label": "English", "vtt_content": SAMPLE_VTT, "offset_ms": 0, "default": True},
    )
    assert r_en.status_code == 200 and r_en.json()["master_updated"] is True

    r_zh = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {"language": "zh", "label": "Chinese", "vtt_content": SAMPLE_VTT, "offset_ms": 200, "default": False},
    )
    assert r_zh.status_code == 200 and r_zh.json()["master_updated"] is True

    rm = _req(app, "GET", "/v1/assets/asset_seed_01/hls/master.m3u8")
    assert rm.status_code == 200
    text = rm.text
    assert '#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs"' in text
    assert 'LANGUAGE="en"' in text and 'DEFAULT=YES' in text and 'URI="subtitles/en.vtt"' in text
    assert 'LANGUAGE="zh"' in text and 'DEFAULT=NO' in text and 'URI="subtitles/zh.vtt"' in text
    stream_lines = [ln for ln in text.splitlines() if ln.startswith("#EXT-X-STREAM-INF:")]
    assert len(stream_lines) == 3
    for ln in stream_lines:
        assert 'SUBTITLES="subs"' in ln


def test_30_m3_malformed_webvtt_rejected_400(app_ctx):
    app, _ = app_ctx
    # Confirm endpoint works on valid input first
    ok = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {"language": "en", "label": "English", "vtt_content": SAMPLE_VTT, "offset_ms": 0},
    )
    assert ok.status_code == 200

    no_header = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {"language": "fr", "label": "French", "vtt_content": "00:00:01.000 --> 00:00:02.000\nMissing header\n"},
    )
    assert no_header.status_code == 400

    reversed_ts = _req(
        app,
        "POST",
        "/v1/assets/asset_seed_01/subtitles/sync",
        {"language": "fr", "label": "French", "vtt_content": "WEBVTT\n\n00:00:05.000 --> 00:00:02.000\nBackwards\n"},
    )
    assert reversed_ts.status_code == 400


# =============================================================================
# M4: Priority-Preemptive DAG Scheduler, Backoff & Concurrency (T31 - T36)
# =============================================================================

def test_31_m4_priority_preemption_runs_higher_priority_first(app_ctx):
    app, cfg = app_ctx
    j_low = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "p_low", "asset_id": "asset_seed_01", "stage": "transcode", "priority": 10})
    cfg.clock.advance_ms(10)
    j_med = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "p_med", "asset_id": "asset_seed_01", "stage": "package", "priority": 50})
    cfg.clock.advance_ms(10)
    j_high = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "p_high", "asset_id": "asset_seed_01", "stage": "publish", "priority": 95})
    assert j_low.status_code == 200 and j_med.status_code == 200 and j_high.status_code == 200

    t1 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    t2 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    t3 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    order = [t1["executed"][0]["job_key"], t2["executed"][0]["job_key"], t3["executed"][0]["job_key"]]
    assert order == ["p_high", "p_med", "p_low"]


def test_32_m4_dag_dependencies_block_downstream_until_parent_completes(app_ctx):
    app, _ = app_ctx
    a = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "dag_a", "asset_id": "asset_seed_01", "stage": "transcode", "priority": 20})
    assert a.status_code == 200
    a_id = a.json()["job_id"]

    b = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "dag_b", "asset_id": "asset_seed_01", "stage": "package", "priority": 90, "depends_on": [a_id]})
    assert b.status_code == 200
    b_id = b.json()["job_id"]

    c = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "dag_c", "asset_id": "asset_seed_01", "stage": "publish", "priority": 100, "depends_on": [b_id]})
    assert c.status_code == 200

    # Even though C (100) and B (90) have higher priority than A (20), DAG must execute strictly A -> B -> C
    r1 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    r2 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    r3 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    assert [r1["executed"][0]["job_key"], r2["executed"][0]["job_key"], r3["executed"][0]["job_key"]] == ["dag_a", "dag_b", "dag_c"]


def test_33_m4_circular_dag_dependency_rejected_400(app_ctx):
    app, _ = app_ctx
    a_id = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "cyc_a", "asset_id": "asset_seed_01", "stage": "transcode"}).json()["job_id"]
    b_id = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "cyc_b", "asset_id": "asset_seed_01", "stage": "package", "depends_on": [a_id]}).json()["job_id"]
    c_id = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "cyc_c", "asset_id": "asset_seed_01", "stage": "publish", "depends_on": [b_id]}).json()["job_id"]

    # Adding A -> C creates cycle A -> C -> B -> A; must be rejected with 400
    r_cyc = _req(app, "POST", f"/v1/scheduler/jobs/{a_id}/dependencies", {"depends_on_job_id": c_id})
    assert r_cyc.status_code == 400

    # Self-dependency must also be rejected with 400
    r_self = _req(app, "POST", f"/v1/scheduler/jobs/{a_id}/dependencies", {"depends_on_job_id": a_id})
    assert r_self.status_code == 400


def test_34_m4_exponential_backoff_retry_and_eventual_recovery(app_ctx):
    app, cfg = app_ctx
    t0 = cfg.clock.now_ms()
    rj = _req(
        app,
        "POST",
        "/v1/scheduler/jobs",
        {
            "job_key": "backoff_job",
            "asset_id": "asset_seed_01",
            "stage": "transcode",
            "priority": 80,
            "max_retries": 3,
            "base_backoff_ms": 1000,
            "simulate_failures": 3,
        },
    )
    assert rj.status_code == 200
    jid = rj.json()["job_id"]

    # Attempt 1 fails -> backoff = 1000 * 2^0 = 1000ms
    t1 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    assert t1["executed"][0]["outcome"] == "retry_scheduled"
    j_state = _req(app, "GET", f"/v1/scheduler/jobs/{jid}").json()
    assert j_state["status"] == "queued" and j_state["next_retry_at_ms"] == t0 + 1000

    # Too early (+999ms) -> must NOT execute
    cfg.clock.advance_ms(999)
    assert _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()["executed_count"] == 0

    # At +1000ms -> Attempt 2 fails -> backoff = 1000 * 2^1 = 2000ms -> next_retry = t0 + 3000
    cfg.clock.advance_ms(1)
    t2 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    assert t2["executed"][0]["outcome"] == "retry_scheduled"
    assert _req(app, "GET", f"/v1/scheduler/jobs/{jid}").json()["next_retry_at_ms"] == t0 + 3000

    # Too early (+1999ms after t0+1000) -> must NOT execute
    cfg.clock.advance_ms(1999)
    assert _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()["executed_count"] == 0

    # At +3000ms -> Attempt 3 fails -> backoff = 1000 * 2^2 = 4000ms -> next_retry = t0 + 7000
    cfg.clock.advance_ms(1)
    t3 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    assert t3["executed"][0]["outcome"] == "retry_scheduled"
    assert _req(app, "GET", f"/v1/scheduler/jobs/{jid}").json()["next_retry_at_ms"] == t0 + 7000

    # Too early (+3999ms after t0+3000; distinguishes exponential 4000ms from linear 3000ms!)
    cfg.clock.advance_ms(3999)
    assert _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()["executed_count"] == 0

    # At +7000ms -> Attempt 4 succeeds!
    cfg.clock.advance_ms(1)
    t4 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    assert t4["executed"][0]["outcome"] == "completed"
    j_final = _req(app, "GET", f"/v1/scheduler/jobs/{jid}").json()
    assert j_final["status"] == "completed" and j_final["attempts"] == 4


def test_35_m4_retry_exhaustion_transitions_to_dead_letter(app_ctx):
    app, cfg = app_ctx
    rj = _req(
        app,
        "POST",
        "/v1/scheduler/jobs",
        {
            "job_key": "dlq_job",
            "asset_id": "asset_seed_01",
            "stage": "transcode",
            "max_retries": 1,
            "base_backoff_ms": 500,
            "simulate_failures": 5,
        },
    )
    assert rj.status_code == 200
    jid = rj.json()["job_id"]

    # Attempt 1 fails -> retry scheduled
    assert _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()["executed"][0]["outcome"] == "retry_scheduled"
    # Advance +500ms -> Attempt 2 exceeds max_retries=1 -> dead_letter
    cfg.clock.advance_ms(500)
    t2 = _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()
    assert t2["executed"][0]["outcome"] == "dead_letter"

    j_state = _req(app, "GET", f"/v1/scheduler/jobs/{jid}").json()
    assert j_state["status"] == "dead_letter"
    # Further ticks do not re-run dead_letter job
    cfg.clock.advance_ms(10_000)
    assert _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()["executed_count"] == 0
    metrics = _req(app, "GET", "/v1/scheduler/metrics").json()
    assert metrics["counts"]["dead_letter"] == 1


def test_36_m4_job_key_idempotency_and_16_thread_concurrent_tick_no_duplicates(app_ctx):
    app, _ = app_ctx
    # 1. job_key idempotency check
    r1 = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "idem_key_01", "asset_id": "asset_seed_01", "stage": "transcode", "priority": 70})
    r2 = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": "idem_key_01", "asset_id": "asset_seed_01", "stage": "transcode", "priority": 70})
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["job_id"] == r2.json()["job_id"]
    assert r1.json()["deduplicated"] is False and r2.json()["deduplicated"] is True

    # 2. Enqueue 7 more unique jobs (8 total) and hammer tick from 16 concurrent threads
    for i in range(2, 9):
        rk = _req(app, "POST", "/v1/scheduler/jobs", {"job_key": f"idem_key_{i:02d}", "asset_id": "asset_seed_01", "stage": "transcode", "priority": 50 + i})
        assert rk.status_code == 200

    def _worker_tick(_idx: int):
        return _req(app, "POST", "/v1/scheduler/tick", {"max_jobs": 1}).json()

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(_worker_tick, range(16)))

    executed_ids = [item["job_id"] for res in results for item in res["executed"]]
    assert len(executed_ids) == 8
    assert len(set(executed_ids)) == 8

    metrics = _req(app, "GET", "/v1/scheduler/metrics").json()
    assert metrics["counts"]["completed"] == 8
    assert metrics["duplicate_executions"] == 0
    assert len(metrics["execution_order"]) == 8
    assert len(set(metrics["execution_order"])) == 8
