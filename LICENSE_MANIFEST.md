# Source Provenance & Licensing Manifest

## 1. Original Authorship Declaration
All task specifications, 4-module media processing and HLS packaging source code (`environment/app/`), cross-module evolution oracle solution (`solution/`), independent 36-test grading suite (`tests/`), milestone dependency DAG & checkpoints (`milestones/`), 18-mutant mutation testing harness (`verification/`), synthetic media chunk/WebVTT fixtures, and audit reports (`audit/`) in **`b4-harbor-media-pipeline-evolution`** were **100% originally authored for ClawHunt Order `#16899`**.

- **Zero Real Production Data / Copyrighted Media / PII**: All binary media chunks, HLS playlists, and WebVTT caption samples are deterministically synthesized test fixtures containing zero copyrighted video/audio files, zero personal identifiers, and zero production credentials.
- **Original Construction**: Built from scratch to test genuine cross-module engineering dependencies across upload integrity, RFC 8216 HLS packaging, WebVTT timeline normalization, and concurrent priority DAG scheduling (never derived by stripping an existing open-source codebase).

## 2. Grant of Rights (AI Model Training, Evaluation & Derivative Modification)
The author grants the client and ClawHunt a perpetual, worldwide, royalty-free, non-exclusive license under **MIT / CC-BY-4.0 compatible terms** covering all original source code, synthetic fixtures, test suites, rubrics, and documentation in this repository, **explicitly authorizing**:
1. **AI Model Training & Fine-Tuning** (pre-training, SFT, RL, trajectory training, and evaluation).
2. **Automated & Human Benchmarking / Evaluation**.
3. **Modification, Adaptation, Translation, and Derivative Works (允许改写加工)**.

## 3. Open-Source Runtime Dependencies
All external packages are standard public PyPI libraries pinned in `environment/requirements.txt` and enumerated in `third_party_licenses.json`:

| Package | Pinned Version | License | Source |
| :--- | :--- | :--- | :--- |
| `fastapi` | `0.115.6` | MIT | https://pypi.org/project/fastapi/ |
| `uvicorn` | `0.34.0` | BSD-3-Clause | https://pypi.org/project/uvicorn/ |
| `pydantic` | `2.10.3` | MIT | https://pypi.org/project/pydantic/ |
| `httpx` | `0.28.1` | BSD-3-Clause | https://pypi.org/project/httpx/ |
| `pytest` | `8.3.4` | MIT | https://pypi.org/project/pytest/ |
| `pytest-asyncio` | `0.24.0` | Apache-2.0 | https://pypi.org/project/pytest-asyncio/ |
| `prometheus-client` | `0.21.1` | Apache-2.0 | https://pypi.org/project/prometheus-client/ |
| `python:3.12-slim` (base image) | `3.12` | PSF-2.0 | https://hub.docker.com/_/python |
