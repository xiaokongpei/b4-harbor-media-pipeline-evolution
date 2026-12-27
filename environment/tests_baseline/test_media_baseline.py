"""12 legacy business regression tests that MUST pass on baseline AND after evolution."""
from __future__ import annotations

import asyncio
import base64
import hashlib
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


def _req(app, method, path, payload=None):
    async def _do():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://media.local") as c:
            return await c.request(method, path, json=payload)

    return asyncio.run(_do())


def test_01_health_endpoint(app_ctx):
    app, _ = app_ctx
    r = _req(app, "GET", "/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_02_seeded_asset_01_readable(app_ctx):
    app, _ = app_ctx
    r = _req(app, "GET", "/v1/assets/asset_seed_01")
    assert r.status_code == 200 and r.json()["duration_ms"] == 12000


def test_03_seeded_asset_02_readable(app_ctx):
    app, _ = app_ctx
    r = _req(app, "GET", "/v1/assets/asset_seed_02")
    assert r.status_code == 200 and r.json()["duration_ms"] == 16500


def test_04_missing_asset_returns_404(app_ctx):
    app, _ = app_ctx
    r = _req(app, "GET", "/v1/assets/does_not_exist")
    assert r.status_code == 404


def test_05_whole_asset_upload_stores_sha256_and_bytes(app_ctx):
    app, cfg = app_ctx
    raw = b"LEGACY_VIDEO_STREAM_PAYLOAD_12345"
    r = _req(
        app,
        "POST",
        "/v1/assets",
        {
            "asset_id": "asset_leg_01",
            "title": "Legacy Clip",
            "data_b64": base64.b64encode(raw).decode("ascii"),
            "duration_ms": 9500,
        },
    )
    assert r.status_code == 200
    assert r.json()["sha256"] == hashlib.sha256(raw).hexdigest()
    assert (cfg.assets_dir / "asset_leg_01.bin").read_bytes() == raw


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
