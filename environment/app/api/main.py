"""FastAPI application wiring the 4 media processing modules (baseline)."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app.common.config import PlatformConfig
from app.media.packager import LegacyMediaPackager
from app.scheduler.worker import LegacyJobWorker
from app.subtitle.vtt import LegacySubtitleStore
from app.upload.service import LegacyUploadService


class WholeUploadReq(BaseModel):
    asset_id: str
    title: str
    data_b64: str
    duration_ms: int
    source_bitrate_kbps: int = 2500


class LegacyPackageReq(BaseModel):
    segment_duration_s: float = 4.0


class RawSubtitleReq(BaseModel):
    language: str
    content: str


class LegacyJobReq(BaseModel):
    asset_id: str
    stage: str = "transcode"


def create_app(config: PlatformConfig) -> FastAPI:
    uploader = LegacyUploadService(config)
    packager = LegacyMediaPackager(config)
    subtitles = LegacySubtitleStore(config)
    worker = LegacyJobWorker(config)

    app = FastAPI(title="media-pipeline-platform")
    app.state.config = config

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "media-pipeline"}

    @app.post("/v1/assets")
    async def upload_asset(req: WholeUploadReq):
        return uploader.upload_whole_asset(
            asset_id=req.asset_id,
            title=req.title,
            data_b64=req.data_b64,
            duration_ms=req.duration_ms,
            source_bitrate_kbps=req.source_bitrate_kbps,
        )

    @app.get("/v1/assets/{asset_id}")
    async def get_asset(asset_id: str):
        asset = uploader.get_asset(asset_id)
        if not asset:
            raise HTTPException(status_code=404, detail="asset not found")
        return asset

    @app.post("/v1/assets/{asset_id}/package")
    async def package_legacy(asset_id: str, req: LegacyPackageReq):
        try:
            return packager.package_single(asset_id, segment_duration_s=req.segment_duration_s)
        except KeyError:
            raise HTTPException(status_code=404, detail="asset not found")

    @app.get("/v1/assets/{asset_id}/hls/legacy/index.m3u8")
    async def get_legacy_playlist(asset_id: str):
        p = config.hls_dir / asset_id / "legacy" / "index.m3u8"
        if not p.exists():
            raise HTTPException(status_code=404, detail="playlist not found")
        return PlainTextResponse(p.read_text(encoding="utf-8"), media_type="application/vnd.apple.mpegurl")

    @app.post("/v1/assets/{asset_id}/subtitles/raw")
    async def save_raw_subtitle(asset_id: str, req: RawSubtitleReq):
        if not uploader.get_asset(asset_id):
            raise HTTPException(status_code=404, detail="asset not found")
        return subtitles.save_raw(asset_id, req.language, req.content)

    @app.post("/v1/jobs")
    async def create_legacy_job(req: LegacyJobReq):
        if not uploader.get_asset(req.asset_id):
            raise HTTPException(status_code=404, detail="asset not found")
        return worker.enqueue_simple(req.asset_id, req.stage)

    @app.get("/v1/jobs/{job_id}")
    async def get_legacy_job(job_id: str):
        job = worker.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="job not found")
        return job

    @app.post("/v1/scheduler/run-once")
    async def run_legacy_fifo():
        return worker.run_fifo_once()

    return app
