# Milestone Breakdown & Dependency DAG (`b4-harbor-media-pipeline-evolution`)

## Dependency DAG

```mermaid
flowchart LR
    M1["M1: Resumable Chunked Upload & SHA-256 Merge"] --> M2["M2: ABR Multi-Bitrate HLS Packaging"]
    M2 --> M3["M3: WebVTT Subtitle Sync & HLS Attachment"]
    M2 --> M4["M4: Priority-Preemptive DAG Scheduler & Concurrency"]
    M3 --> M4
```

## Milestone Definitions & Executable Checkpoints

| Milestone | Scope | Key Modules | Executable Checkpoint | Graded Tests |
| :--- | :--- | :--- | :--- | :--- |
| **M1** | Resumable upload sessions, per-chunk SHA-256 validation, out-of-order assembly, idempotent retry dedup, conflict `409`, missing chunk `409`, assembled SHA-256 `422` | `app/upload/resumable.py`, `app/api/main.py` | `milestones/checkpoints/check_m1.py` | `T13` – `T18` (6 tests) |
| **M2** | Multi-bitrate ABR HLS packaging, RFC 8216 `ceil(max(seg))` `EXT-X-TARGETDURATION`, bandwidth-descending `master.m3u8`, `#EXT-X-ENDLIST`, M1→M2 integration | `app/media/abr_packager.py`, `app/api/main.py` | `milestones/checkpoints/check_m2.py` | `T19` – `T24` (6 tests) |
| **M3** | Strict WebVTT parsing, positive/negative `offset_ms` shifting, clamping negative starts to `00:00:00.000`, dropping `end <= 0` cues, deterministic overlap repair, automatic `#EXT-X-MEDIA` master re-link | `app/subtitle/vtt_sync.py`, `app/media/abr_packager.py`, `app/api/main.py` | `milestones/checkpoints/check_m3.py` | `T25` – `T30` (6 tests) |
| **M4** | `job_key` idempotency, priority preemption, DAG `depends_on` gating, cycle rejection (`400`), exponential backoff `base * 2^(attempt-1)`, `dead_letter` transition, 16-thread SQLite `BEGIN IMMEDIATE` atomic claiming | `app/scheduler/priority_dag.py`, `app/api/main.py` | `milestones/checkpoints/check_m4.py` | `T31` – `T36` (6 tests) |

## Cross-Module Regression Contract
Every milestone must preserve 100% compatibility with `T01` – `T12` (`environment/tests_baseline/test_media_baseline.py`).
