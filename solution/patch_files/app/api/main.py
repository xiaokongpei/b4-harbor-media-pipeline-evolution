"""FastAPI application wiring legacy endpoints plus M1-M4 cross-module evolution endpoints."""
from __future__ import annotations

from typing import Any
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.common.config import PlatformConfig
from app.media.abr_packager import ABRPackager, PackagerError
from app.media.packager import LegacyMediaPackager
from app.scheduler.priority_dag import PriorityDAGScheduler, SchedulerError
from app.scheduler.worker import LegacyJobWorker
from app.subtitle.vtt import LegacySubtitleStore
from app.subtitle.vtt_sync import SubtitleError, SubtitleSyncService
from app.upload.resumable import ResumableUploadManager, UploadError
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


class UploadSessionReq(BaseModel):
    asset_id: str
    title: str
    total_chunks: int
    expected_sha256: str
    duration_ms: int
    source_bitrate_kbps: int = 2500


class UploadChunkReq(BaseModel):
    data_b64: str
    chunk_sha256: str


class ABRPackageReq(BaseModel):
    renditions: list[dict[str, Any]] | None = None
    segment_durations_s: list[float] | None = None


class SubtitleSyncReq(BaseModel):
    language: str
    label: str
    vtt_content: str
    offset_ms: int = 0
    default: bool = False


class SchedulerJobReq(BaseModel):
    job_key: str
    asset_id: str
    stage: str = "transcode"
    priority: int = 50
    depends_on: list[str] = Field(default_factory=list)
    max_retries: int = 2
    base_backoff_ms: int = 1000
    simulate_failures: int = 0


class AddDepReq(BaseModel):
    depends_on_job_id: str


class SchedulerTickReq(BaseModel):
    max_jobs: int = 1


def create_app(config: PlatformConfig) -> FastAPI:
    uploader = LegacyUploadService(config)
    packager = LegacyMediaPackager(config)
    subtitles = LegacySubtitleStore(config)
    worker = LegacyJobWorker(config)

    resumable = ResumableUploadManager(config)
    abr = ABRPackager(config)
    vtt_sync = SubtitleSyncService(config, abr)
    dag_sched = PriorityDAGScheduler(config)

    app = FastAPI(title="media-pipeline-platform")
    app.state.config = config
    app.state.scheduler = dag_sched

    # ---- Legacy Endpoints (100% preserved) ----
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

    # ---- M1: Resumable Chunked Upload Endpoints ----
    @app.post("/v1/uploads/sessions")
    async def create_upload_session(req: UploadSessionReq):
        try:
            return resumable.create_session(
                asset_id=req.asset_id,
                title=req.title,
                total_chunks=req.total_chunks,
                expected_sha256=req.expected_sha256,
                duration_ms=req.duration_ms,
                source_bitrate_kbps=req.source_bitrate_kbps,
            )
        except UploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @app.put("/v1/uploads/{session_id}/chunks/{chunk_index}")
    async def put_upload_chunk(session_id: str, chunk_index: int, req: UploadChunkReq):
        try:
            return resumable.upload_chunk(session_id, chunk_index, req.data_b64, req.chunk_sha256)
        except UploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @app.post("/v1/uploads/{session_id}/complete")
    async def complete_upload_session(session_id: str):
        try:
            return resumable.complete_session(session_id)
        except UploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    # ---- M2: ABR HLS Multi-Bitrate Packaging Endpoints ----
    @app.post("/v1/assets/{asset_id}/abr-package")
    async def package_abr(asset_id: str, req: ABRPackageReq):
        try:
            return abr.package_abr(
                asset_id=asset_id,
                renditions=req.renditions,
                segment_durations_s=req.segment_durations_s,
            )
        except PackagerError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @app.get("/v1/assets/{asset_id}/hls/master.m3u8")
    async def get_master_playlist(asset_id: str):
        p = config.hls_dir / asset_id / "master.m3u8"
        if not p.exists():
            raise HTTPException(status_code=404, detail="master playlist not found")
        return PlainTextResponse(p.read_text(encoding="utf-8"), media_type="application/vnd.apple.mpegurl")

    @app.get("/v1/assets/{asset_id}/hls/{profile}/index.m3u8")
    async def get_profile_playlist(asset_id: str, profile: str):
        p = config.hls_dir / asset_id / profile / "index.m3u8"
        if not p.exists():
            raise HTTPException(status_code=404, detail="media playlist not found")
        return PlainTextResponse(p.read_text(encoding="utf-8"), media_type="application/vnd.apple.mpegurl")

    # ---- M3: WebVTT Subtitle Sync & HLS Attachment Endpoints ----
    @app.post("/v1/assets/{asset_id}/subtitles/sync")
    async def sync_subtitle(asset_id: str, req: SubtitleSyncReq):
        try:
            return vtt_sync.sync_subtitle(
                asset_id=asset_id,
                language=req.language,
                label=req.label,
                vtt_content=req.vtt_content,
                offset_ms=req.offset_ms,
                default=req.default,
            )
        except SubtitleError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @app.get("/v1/assets/{asset_id}/hls/subtitles/{language}.vtt")
    async def get_synced_subtitle(asset_id: str, language: str):
        p = config.hls_dir / asset_id / "subtitles" / f"{language}.vtt"
        if not p.exists():
            raise HTTPException(status_code=404, detail="subtitle track not found")
        return PlainTextResponse(p.read_text(encoding="utf-8"), media_type="text/vtt")

    # ---- M4: Priority DAG Scheduler Endpoints ----
    @app.post("/v1/scheduler/jobs")
    async def submit_dag_job(req: SchedulerJobReq):
        try:
            return dag_sched.submit_job(
                job_key=req.job_key,
                asset_id=req.asset_id,
                stage=req.stage,
                priority=req.priority,
                depends_on=req.depends_on,
                max_retries=req.max_retries,
                base_backoff_ms=req.base_backoff_ms,
                simulate_failures=req.simulate_failures,
            )
        except SchedulerError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @app.post("/v1/scheduler/jobs/{job_id}/dependencies")
    async def add_job_dependency(job_id: str, req: AddDepReq):
        try:
            return dag_sched.add_dependency(job_id, req.depends_on_job_id)
        except SchedulerError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    @app.post("/v1/scheduler/tick")
    async def tick_scheduler(req: SchedulerTickReq):
        return dag_sched.tick(max_jobs=req.max_jobs)

    @app.get("/v1/scheduler/jobs/{job_id}")
    async def get_dag_job(job_id: str):
        job = dag_sched.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="job not found")
        return job

    @app.get("/v1/scheduler/metrics")
    async def get_scheduler_metrics():
        return dag_sched.metrics()

    return app
