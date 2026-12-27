#!/usr/bin/env python3
"""18-mutant mutation testing suite validating grading test rigor across M1-M4."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
PYTHON_BIN = os.environ.get("PYTHON_BIN", sys.executable)

MUTANTS = [
    # M1: Resumable Chunked Upload & SHA-256 Integrity (5 mutants)
    {
        "id": "MUT-01",
        "milestone": "M1",
        "file": "app/upload/resumable.py",
        "description": "Assemble chunks in reverse index order instead of strict 0..N-1 order",
        "target": '            for idx in range(total_chunks):\n                with open(present[idx], "rb") as fp:',
        "replacement": '            for idx in sorted(present.keys(), reverse=True):\n                with open(present[idx], "rb") as fp:',
    },
    {
        "id": "MUT-02",
        "milestone": "M1",
        "file": "app/upload/resumable.py",
        "description": "Skip per-chunk SHA-256 integrity verification",
        "target": "            if actual_sha != expected_chunk_sha:",
        "replacement": "            if False and actual_sha != expected_chunk_sha:",
    },
    {
        "id": "MUT-03",
        "milestone": "M1",
        "file": "app/upload/resumable.py",
        "description": "Skip duplicate chunk idempotent deduplication and conflict 409 check",
        "target": "            if existing:",
        "replacement": "            if False and existing:",
    },
    {
        "id": "MUT-04",
        "milestone": "M1",
        "file": "app/upload/resumable.py",
        "description": "Silently skip missing chunks during complete instead of returning HTTP 409",
        "target": '            if missing:\n                raise UploadError(409, f"missing chunks: {missing}")\n\n            # Assemble strictly in ascending chunk_index order 0..total_chunks-1\n            hasher = hashlib.sha256()\n            merged = bytearray()\n            for idx in range(total_chunks):',
        "replacement": '            if False and missing:\n                raise UploadError(409, f"missing chunks: {missing}")\n\n            # Assemble strictly in ascending chunk_index order 0..total_chunks-1\n            hasher = hashlib.sha256()\n            merged = bytearray()\n            for idx in sorted(present.keys()):',
    },
    {
        "id": "MUT-05",
        "milestone": "M1",
        "file": "app/upload/resumable.py",
        "description": "Skip final assembled SHA-256 verification (422)",
        "target": '            if final_sha != sess["expected_sha256"]:',
        "replacement": '            if False and final_sha != sess["expected_sha256"]:',
    },
    # M2: ABR Multi-Bitrate HLS Packaging (4 mutants)
    {
        "id": "MUT-06",
        "milestone": "M2",
        "file": "app/media/abr_packager.py",
        "description": "Use math.floor instead of math.ceil for RFC 8216 EXT-X-TARGETDURATION",
        "target": "            target_duration_s = int(math.ceil(max(segs)))",
        "replacement": "            target_duration_s = int(math.floor(max(segs)))",
    },
    {
        "id": "MUT-07",
        "milestone": "M2",
        "file": "app/media/abr_packager.py",
        "description": "Omit #EXT-X-ENDLIST terminator from media playlists",
        "target": '                media_lines.append("#EXT-X-ENDLIST")',
        "replacement": "                pass  # mutated: omit EXT-X-ENDLIST",
    },
    {
        "id": "MUT-08",
        "milestone": "M2",
        "file": "app/media/abr_packager.py",
        "description": "Sort master playlist renditions ascending instead of descending bandwidth",
        "target": "                ORDER BY bandwidth DESC, profile ASC",
        "replacement": "                ORDER BY bandwidth ASC, profile ASC",
    },
    {
        "id": "MUT-09",
        "milestone": "M2",
        "file": "app/media/abr_packager.py",
        "description": "Drop #EXT-X-MEDIA subtitle linkage and SUBTITLES group attribute in master.m3u8",
        "target": "        has_subs = len(subs) > 0",
        "replacement": "        has_subs = False\n        subs = []",
    },
    # M3: WebVTT Subtitle Sync & Overlap Repair (4 mutants)
    {
        "id": "MUT-10",
        "milestone": "M3",
        "file": "app/subtitle/vtt_sync.py",
        "description": "Drop cues with shifted start_ms < 0 instead of clamping start to 00:00:00.000",
        "target": "        if new_start < 0:\n            new_start = 0",
        "replacement": "        if new_start < 0:\n            dropped += 1\n            continue",
    },
    {
        "id": "MUT-11",
        "milestone": "M3",
        "file": "app/subtitle/vtt_sync.py",
        "description": "Keep cues with shifted end_ms <= 0 alive instead of dropping them",
        "target": "        if new_end <= 0:\n            dropped += 1\n            continue",
        "replacement": "        if new_end <= 0:\n            new_end = 100",
    },
    {
        "id": "MUT-12",
        "milestone": "M3",
        "file": "app/subtitle/vtt_sync.py",
        "description": "Skip deterministic overlapping WebVTT cue repair",
        "target": "        if cleaned and cleaned[-1].end_ms > cue.start_ms:",
        "replacement": "        if False and cleaned and cleaned[-1].end_ms > cue.start_ms:",
    },
    {
        "id": "MUT-13",
        "milestone": "M3",
        "file": "app/subtitle/vtt_sync.py",
        "description": "Accept headerless WebVTT text instead of enforcing strict WEBVTT header (400)",
        "target": '    if not text.startswith("WEBVTT"):\n        raise SubtitleError(400, "Malformed WebVTT: missing WEBVTT header")\n\n    blocks = re.split(r"\\n{2,}", text)\n    cues: list[VttCue] = []\n    for block in blocks[1:]:',
        "replacement": '    blocks = re.split(r"\\n{2,}", text)\n    cues: list[VttCue] = []\n    for block in (blocks[1:] if text.startswith("WEBVTT") else blocks):',
    },
    # M4: Priority-Preemptive DAG Scheduler, Backoff & Concurrency (5 mutants)
    {
        "id": "MUT-14",
        "milestone": "M4",
        "file": "app/scheduler/priority_dag.py",
        "description": "Schedule FIFO by created_at_ms instead of priority preemption",
        "target": "                ORDER BY priority DESC, created_at_ms ASC, job_id ASC",
        "replacement": "                ORDER BY created_at_ms ASC, job_id ASC",
    },
    {
        "id": "MUT-15",
        "milestone": "M4",
        "file": "app/scheduler/priority_dag.py",
        "description": "Ignore depends_on DAG readiness gating when claiming jobs",
        "target": "                if all(d in completed_set for d in deps):",
        "replacement": "                if True or all(d in completed_set for d in deps):",
    },
    {
        "id": "MUT-16",
        "milestone": "M4",
        "file": "app/scheduler/priority_dag.py",
        "description": "Bypass circular dependency detection in DAG edge updates",
        "target": "            if self._has_cycle(graph, job_id):",
        "replacement": "            if False and self._has_cycle(graph, job_id):",
    },
    {
        "id": "MUT-17",
        "milestone": "M4",
        "file": "app/scheduler/priority_dag.py",
        "description": "Use linear backoff (base * attempt) instead of exponential backoff (base * 2^(attempt-1))",
        "target": "                        backoff = base_backoff * (2 ** (attempt - 1))",
        "replacement": "                        backoff = base_backoff * attempt",
    },
    {
        "id": "MUT-18",
        "milestone": "M4",
        "file": "app/scheduler/priority_dag.py",
        "description": "Never transition exhausted retries into dead_letter state",
        "target": "                    if attempt <= max_retries:",
        "replacement": "                    if True or attempt <= max_retries:",
    },
]


def main() -> int:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="harbor_media_mut_") as tmp_dir:
        base_oracle = pathlib.Path(tmp_dir) / "oracle_base"
        shutil.copytree(ROOT / "environment", base_oracle)
        apply_proc = subprocess.run(
            ["bash", str(ROOT / "solution/solve.sh")],
            env=dict(os.environ, WORKSPACE_DIR=str(base_oracle)),
            capture_output=True,
            text=True,
        )
        if apply_proc.returncode != 0:
            print(apply_proc.stdout, apply_proc.stderr, file=sys.stderr)
            return 1

        results = []
        killed = 0
        for m in MUTANTS:
            m_ws = pathlib.Path(tmp_dir) / m["id"]
            shutil.copytree(base_oracle, m_ws)
            target_file = m_ws / m["file"]
            src = target_file.read_text(encoding="utf-8")
            if m["target"] not in src:
                raise RuntimeError(f"Mutant {m['id']} target snippet not found in {m['file']}")
            target_file.write_text(src.replace(m["target"], m["replacement"], 1), encoding="utf-8")

            t0 = time.monotonic()
            proc = subprocess.run(
                [PYTHON_BIN, "-m", "pytest", "-q", "-x", str(ROOT / "tests/test_outputs.py")],
                env=dict(os.environ, PYTHONPATH=str(m_ws)),
                capture_output=True,
                text=True,
            )
            dur_s = round(time.monotonic() - t0, 3)
            status = "KILLED" if proc.returncode != 0 else "SURVIVED"
            if status == "KILLED":
                killed += 1
            failing_line = ""
            for ln in (proc.stdout + "\n" + proc.stderr).splitlines():
                if ln.startswith("FAILED "):
                    failing_line = ln
                    break
            print(f"  {m['id']} [{m['milestone']}] -> {status} ({dur_s}s) {failing_line}")
            results.append(
                {
                    "id": m["id"],
                    "milestone": m["milestone"],
                    "file": m["file"],
                    "description": m["description"],
                    "status": status,
                    "duration_s": dur_s,
                    "caught_by": failing_line,
                }
            )

    total = len(MUTANTS)
    kill_rate = round(killed / total, 4)
    passed = kill_rate >= 0.90
    report = {
        "task_id": "b4-harbor-media-pipeline-evolution",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "total_mutants": total,
        "killed": killed,
        "survived": total - killed,
        "kill_rate": kill_rate,
        "threshold": 0.90,
        "passed": passed,
        "total_duration_s": round(time.monotonic() - started, 3),
        "mutants": results,
    }
    (ROOT / "verification/mutation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    md_lines = [
        "# Mutation Testing Summary (`b4-harbor-media-pipeline-evolution`)",
        "",
        f"- **Generated At**: `{report['generated_at']}`",
        f"- **Total Mutants**: `{total}`",
        f"- **Detected (Caught)**: `{killed}/{total}` (**{kill_rate * 100:.1f}%**)",
        f"- **Threshold**: `>= 90.0%` — **{'PASS' if passed else 'FAIL'}**",
        "",
        "| ID | Milestone | Target Module | Injected Defect | Verdict | Caught By |",
        "| :--- | :---: | :--- | :--- | :---: | :--- |",
    ]
    for r in results:
        caught = f"`{r['caught_by']}`" if r["caught_by"] else "—"
        md_lines.append(
            f"| {r['id']} | {r['milestone']} | `{r['file']}` | {r['description']} | **{r['status']}** | {caught} |"
        )
    (ROOT / "verification/MUTATION_SUMMARY.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"\nMutation Testing Result: {killed}/{total} ({kill_rate * 100:.1f}%) — {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
