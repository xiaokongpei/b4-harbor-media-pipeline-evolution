# Harbor Engineering Task: Media Transcoding & HLS Distribution Cross-Module Evolution

## Task Overview
You are working on a 4-module pure-Python media processing and HLS packaging platform (`environment/app/`):
1. **`upload`** (`app/upload/`): Media asset ingestion (currently supports simple single-shot upload only).
2. **`media`** (`app/media/`): HLS manifest generation (currently generates a single static playlist only).
3. **`subtitle`** (`app/subtitle/`): Caption storage (currently stores raw unparsed text without WebVTT timing synchronization).
4. **`scheduler`** (`app/scheduler/`): Transcoding job runner (currently processes jobs in naive FIFO order with no DAG dependencies, retries, or concurrency locking).
5. **`api`** (`app/api/main.py`): FastAPI service wiring all four modules and SQLite WAL state together.

All 12 legacy business regression tests (`tests_baseline/test_media_baseline.py`) currently pass. You must preserve **100% compatibility** with all 12 legacy tests while evolving the platform across all four tightly coupled modules (`M1`–`M4`).

---

## Requirements (Milestones M1–M4)

### M1: Resumable Chunked Upload with SHA-256 Integrity & Idempotent Merge
- **`POST /v1/uploads/sessions`**: Create a resumable upload session (`asset_id`, `title`, `total_chunks >= 1`, `expected_sha256`, `duration_ms`, `source_bitrate_kbps`). Returns `session_id` and `status: "open"`.
- **`PUT /v1/uploads/{session_id}/chunks/{chunk_index}`**: Accept a chunk payload (`data_b64` base64-encoded bytes and `chunk_sha256` lowercase hex SHA-256):
  - Reject out-of-range `chunk_index` or bad SHA-256 mismatch with HTTP `400`.
  - Support **out-of-order arrival** and **idempotent retries** on `(session_id, chunk_index)` (re-uploading an identical chunk returns HTTP `200` with `deduplicated: true`; conflicting SHA-256 for an already uploaded index returns `409`).
- **`POST /v1/uploads/{session_id}/complete`**:
  - If any chunk in `0..total_chunks-1` is missing, return HTTP `409` naming missing indices.
  - Assemble chunks strictly in index order `0..total_chunks-1`, compute full SHA-256, and compare against `expected_sha256` (return HTTP `422` if assembled hash mismatches).
  - Persist the merged binary under `<data_dir>/assets/<asset_id>.bin`, mark the session `completed`, and create/update the `assets` row with `status = "uploaded"`, `sha256`, `size_bytes`, `duration_ms`.

### M2: Adaptive Multi-Bitrate (ABR) HLS Master & Media Playlist Packaging
- **`POST /v1/assets/{asset_id}/abr-package`**:
  - Reject unknown asset (`404`) or asset not yet `uploaded`/`ready` (`409`).
  - Accept `renditions` (list of `{profile, bandwidth, resolution, codecs?}`, default 3 profiles: `1080p`, `720p`, `480p`) and `segment_durations_s` (list of positive floats, e.g. `[4.0, 4.2, 3.8]` or derived from `duration_ms`).
  - For each rendition, generate a valid RFC 8216 Media Playlist at `<data_dir>/hls/<asset_id>/<profile>/index.m3u8` containing `#EXTM3U`, `#EXT-X-VERSION:3`, `#EXT-X-TARGETDURATION:<ceil(max_seg_dur)>` (MUST be `>= ceil(max(segment_durations_s))`), `#EXT-X-MEDIA-SEQUENCE:0`, exact `#EXTINF:<dur:.3f>,` lines + segment URIs (`seg_0000.ts`, ...), and `#EXT-X-ENDLIST`.
  - Generate Master Playlist at `<data_dir>/hls/<asset_id>/master.m3u8` containing `#EXTM3U`, `#EXT-X-VERSION:3`, `#EXT-X-INDEPENDENT-SEGMENTS`, `#EXT-X-STREAM-INF:BANDWIDTH=...,RESOLUTION=...,CODECS="..."` sorted from highest to lowest bandwidth (attaching `,SUBTITLES="subs"` whenever subtitle tracks exist for the asset, preceded by `#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",...` lines!).
- **`GET /v1/assets/{asset_id}/hls/master.m3u8`** and **`GET /v1/assets/{asset_id}/hls/{profile}/index.m3u8`**: Serve the generated playlists (`application/vnd.apple.mpegurl`).

### M3: WebVTT Subtitle Timeline Offset Sync, Overlap Repair & HLS Attachment
- **`POST /v1/assets/{asset_id}/subtitles/sync`**:
  - Accept `language`, `label`, `vtt_content`, `offset_ms` (integer, may be positive or negative), and `default` (bool, default `false`).
  - Validate that `vtt_content` begins with `WEBVTT` and has valid cue timing lines (`HH:MM:SS.mmm --> HH:MM:SS.mmm` or `MM:SS.mmm --> MM:SS.mmm`); return HTTP `400` on malformed VTT.
  - Shift every cue's `start_ms` and `end_ms` by `offset_ms`. Drop any cue whose shifted `end_ms <= 0`; clamp any negative `start_ms < 0` strictly to `0` (`00:00:00.000`).
  - Sort cues chronologically by `(start_ms, end_ms)` and deterministically repair overlaps so that for every adjacent pair `cue[i].end_ms <= cue[i+1].start_ms` (trimming `cue[i].end_ms = min(cue[i].end_ms, cue[i+1].start_ms)` and dropping zero/negative-length remnants).
  - Write canonical `WEBVTT` file to `<data_dir>/hls/<asset_id>/subtitles/<language>.vtt`, persist track metadata in `subtitles`, and regenerate `master.m3u8` (if ABR packaged) so `#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",LANGUAGE="<lang>",NAME="<label>",DEFAULT=<YES|NO>,URI="subtitles/<lang>.vtt"` and `SUBTITLES="subs"` are linked automatically.
- **`GET /v1/assets/{asset_id}/hls/subtitles/{language}.vtt`**: Serve the synced WebVTT file (`text/vtt`).

### M4: Priority-Preemptive DAG Scheduler with Exponential Backoff & Concurrency Idempotency
- **`POST /v1/scheduler/jobs`**:
  - Accept `job_key` (idempotency key), `asset_id`, `stage` (`transcode` | `package` | `publish`), `priority` (`1..100`, higher runs first), `depends_on` (list of existing `job_id`s), `max_retries` (default `2`), `base_backoff_ms` (default `1000`), `simulate_failures` (int, default `0`, causes the first `K` attempts to raise transient failure).
  - **Idempotency**: Submitting an already-existing `job_key` returns the existing job (`deduplicated: true`) without creating a duplicate job row.
  - **Cycle Guard**: Reject unknown dependencies (`404`) or circular DAG dependencies (`400`) before persisting.
- **`POST /v1/scheduler/tick`**:
  - Accept `max_jobs` (default `1`). Only jobs in `queued` state with all `depends_on` jobs in `completed` state AND `next_retry_at_ms <= config.clock.now_ms()` are eligible.
  - Always schedule eligible jobs by descending `priority`, then ascending `created_at_ms`, then `job_id` (high priority preempts earlier low-priority queued jobs).
  - Claim jobs atomically in SQLite (`BEGIN IMMEDIATE` conditional status transition) so concurrent worker threads NEVER execute the same job twice!
  - On transient failure (when `attempts <= simulate_failures`): if `attempts <= max_retries`, return job to `queued` with exponential backoff `next_retry_at_ms = now_ms + base_backoff_ms * (2 ** (attempts - 1))`; otherwise transition to `dead_letter`.
  - Record every execution attempt in `job_audit`.
- **`GET /v1/scheduler/jobs/{job_id}`** and **`GET /v1/scheduler/metrics`**: Return full job state, `execution_order`, `attempt_count`, and summary counts (`queued`, `completed`, `dead_letter`, `duplicate_executions`).

---

## Constraints
- Pure Python offline environment: do not call external networks, FFmpeg binaries, or cloud storage APIs.
- Preserve 100% compatibility with `tests_baseline/test_media_baseline.py`.
- Respect `PlatformConfig` paths and `VirtualClock` across all four modules.
