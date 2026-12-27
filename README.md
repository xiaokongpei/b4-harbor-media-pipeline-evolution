# Harbor Task: `b4-harbor-media-pipeline-evolution`

**ClawHunt Order `#16899`** — B4 超长程工程任务环境（Ultra Long Horizon）· 跨模块功能演进 · 音视频处理 · 困难级

## Directory Layout
```text
b4-harbor-media-pipeline-evolution/
├── task.toml                              # Official Harbor v1.0 task configuration
├── README.md                              # Overview & reproducible verification guide
├── instruction.md                         # Engineering specification & invariants (M1-M4)
├── LICENSE_MANIFEST.md                    # Provenance & AI training/modification license
├── third_party_licenses.json              # Pinned open-source dependency license manifest
├── environment/                           # Reproducible Harbor baseline environment
│   ├── Dockerfile                         # Pinned python:3.12-slim offline-capable container
│   ├── requirements.txt                   # Locked dependency versions
│   ├── app/                               # 4-module media transcoding & HLS platform
│   │   ├── common/{config,db}.py
│   │   ├── upload/service.py
│   │   ├── media/packager.py
│   │   ├── subtitle/vtt.py
│   │   ├── scheduler/worker.py
│   │   └── api/main.py
│   └── tests_baseline/test_media_baseline.py      # 12 passing legacy regression tests
├── solution/
│   ├── solve.sh                           # Applies M1-M4 cross-module oracle solution
│   └── patch_files/app/                   # Oracle evolution modules & wired FastAPI routes
├── tests/
│   ├── test.sh                            # Harbor grading entrypoint (exit code + reward.txt)
│   └── test_outputs.py                    # 36 black-box grading tests (12 legacy + 24 M1-M4)
├── milestones/
│   ├── MILESTONES.md                      # Milestone breakdown & Mermaid dependency DAG
│   ├── dag.json                           # Machine-readable M1->M2->M3/M4 DAG
│   ├── telemetry_log.json                 # Real recorded timestamps, wait times & tokens
│   └── checkpoints/check_m{1,2,3,4}.py    # Executable per-milestone checkpoint verifiers
├── verification/
│   ├── verify_all.sh                      # One-command full verification suite
│   ├── run_mutation_and_milestones.sh     # Runs M1-M4 checkpoints + 18-mutant suite
│   ├── run_mutation_test.py               # 18-mutant mutation tester
│   ├── verify_audit_and_licenses.py       # Validates task.toml, audits, licenses & checksums
│   ├── baseline_vs_oracle.log             # Empty-submission fail vs Oracle 36/36 pass logs
│   ├── junit_oracle.xml                   # JUnit XML grading output
│   ├── milestone_report.json              # M1-M4 checkpoint results
│   ├── mutation_report.json               # 18-mutant kill rate report
│   ├── MUTATION_SUMMARY.md                # Human-readable mutation testing table
│   └── sha256sums.txt                     # Integrity checksums for all deliverables
└── audit/
    ├── model_trial_trace.json             # End-to-end trial execution trace & telemetry
    └── anti_cheat_audit.md                # Anti-cheat isolation & multi-solution audit
```

## Quick Reproducible Verification

### Option A: Docker (Standard Harbor Execution)
```bash
docker build --no-cache -t b4-media-evolution ./environment

# Empty submission fails (exit 1, /logs/verifier/reward.txt = 0, 12 legacy pass / 24 evolution fail)
docker run --rm -v "$PWD/tests:/tests:ro" b4-media-evolution bash /tests/test.sh

# Oracle solution passes (exit 0, /logs/verifier/reward.txt = 1, 36/36 passed)
docker run --rm -v "$PWD/solution:/solution:ro" -v "$PWD/tests:/tests:ro" \
  b4-media-evolution bash -c "bash /solution/solve.sh && bash /tests/test.sh"
```

### Option B: Clean Python 3.12 Virtual Environment (One-Command Full Suite)
```bash
python3.12 -m venv .venv && .venv/bin/pip install --no-cache-dir -r environment/requirements.txt
PYTHON_BIN="$PWD/.venv/bin/python" bash verification/verify_all.sh
```
