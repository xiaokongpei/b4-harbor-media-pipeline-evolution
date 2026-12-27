"""Configuration and deterministic virtual clock for the media processing platform."""
from __future__ import annotations

import os
import pathlib
import threading
import time
from dataclasses import dataclass, field


class VirtualClock:
    """Thread-safe clock supporting deterministic time progression in tests."""

    def __init__(self, start_epoch_ms: int | None = None):
        self._lock = threading.Lock()
        self._fixed_ms = start_epoch_ms

    def now_ms(self) -> int:
        with self._lock:
            if self._fixed_ms is not None:
                return self._fixed_ms
            return int(time.time() * 1000)

    def set_ms(self, epoch_ms: int | None) -> None:
        with self._lock:
            self._fixed_ms = epoch_ms

    def advance_ms(self, delta_ms: int) -> int:
        with self._lock:
            if self._fixed_ms is None:
                self._fixed_ms = int(time.time() * 1000)
            self._fixed_ms += delta_ms
            return self._fixed_ms


@dataclass
class PlatformConfig:
    data_dir: pathlib.Path = field(
        default_factory=lambda: pathlib.Path(
            os.environ.get("MEDIA_DATA_DIR", "/tmp/media_data")
        )
    )
    clock: VirtualClock = field(default_factory=VirtualClock)

    def __post_init__(self) -> None:
        self.data_dir = pathlib.Path(self.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self.chunks_dir.mkdir(parents=True, exist_ok=True)
        self.hls_dir.mkdir(parents=True, exist_ok=True)

    @property
    def db_path(self) -> pathlib.Path:
        return self.data_dir / "media.db"

    @property
    def assets_dir(self) -> pathlib.Path:
        return self.data_dir / "assets"

    @property
    def chunks_dir(self) -> pathlib.Path:
        return self.data_dir / "chunks"

    @property
    def hls_dir(self) -> pathlib.Path:
        return self.data_dir / "hls"
