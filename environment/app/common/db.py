"""SQLite WAL storage schema and deterministic synthetic media asset seeding."""
from __future__ import annotations

import hashlib
import pathlib
import sqlite3

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA busy_timeout=5000;

CREATE TABLE IF NOT EXISTS assets (
    asset_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'uploaded',
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    source_bitrate_kbps INTEGER NOT NULL DEFAULT 2500,
    created_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS upload_sessions (
    session_id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL,
    title TEXT NOT NULL,
    total_chunks INTEGER NOT NULL,
    expected_sha256 TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    source_bitrate_kbps INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS upload_chunks (
    session_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    chunk_sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    file_path TEXT NOT NULL,
    uploaded_at_ms INTEGER NOT NULL,
    PRIMARY KEY (session_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS renditions (
    asset_id TEXT NOT NULL,
    profile TEXT NOT NULL,
    bandwidth INTEGER NOT NULL,
    resolution TEXT NOT NULL,
    codecs TEXT NOT NULL,
    playlist_path TEXT NOT NULL,
    target_duration_s INTEGER NOT NULL,
    segment_count INTEGER NOT NULL,
    PRIMARY KEY (asset_id, profile)
);

CREATE TABLE IF NOT EXISTS subtitles (
    asset_id TEXT NOT NULL,
    language TEXT NOT NULL,
    label TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    offset_ms INTEGER NOT NULL DEFAULT 0,
    cue_count INTEGER NOT NULL DEFAULT 0,
    vtt_path TEXT NOT NULL,
    PRIMARY KEY (asset_id, language)
);

CREATE TABLE IF NOT EXISTS transcode_jobs (
    job_id TEXT PRIMARY KEY,
    job_key TEXT UNIQUE,
    asset_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 50,
    depends_on_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 2,
    base_backoff_ms INTEGER NOT NULL DEFAULT 1000,
    simulate_failures INTEGER NOT NULL DEFAULT 0,
    next_retry_at_ms INTEGER NOT NULL DEFAULT 0,
    created_at_ms INTEGER NOT NULL,
    started_at_ms INTEGER,
    finished_at_ms INTEGER,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS job_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    recorded_at_ms INTEGER NOT NULL,
    detail TEXT
);
"""


def get_conn(db_path: pathlib.Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


def init_db(db_path: pathlib.Path) -> None:
    conn = get_conn(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def seed_assets(config) -> int:
    """Seed deterministic synthetic media assets for legacy regression and evolution tests."""
    init_db(config.db_path)
    now_ms = config.clock.now_ms()
    seeded = [
        ("asset_seed_01", "Synthetic Documentary Intro", b"SYNTH_MEDIA_FRAME_STREAM_01_" * 16, 12000, 4800),
        ("asset_seed_02", "Synthetic Product Demo Clip", b"SYNTH_MEDIA_FRAME_STREAM_02_" * 12, 16500, 3200),
    ]
    conn = get_conn(config.db_path)
    try:
        for aid, title, raw, dur_ms, kbps in seeded:
            (config.assets_dir / f"{aid}.bin").write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            conn.execute(
                """
                INSERT OR REPLACE INTO assets (
                    asset_id, title, status, sha256, size_bytes, duration_ms, source_bitrate_kbps, created_at_ms
                ) VALUES (?, ?, 'uploaded', ?, ?, ?, ?, ?)
                """,
                (aid, title, digest, len(raw), dur_ms, kbps, now_ms),
            )
        conn.commit()
    finally:
        conn.close()
    return len(seeded)
