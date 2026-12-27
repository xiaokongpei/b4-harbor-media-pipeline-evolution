# Mutation Testing Summary (`b4-harbor-media-pipeline-evolution`)

- **Generated At**: `2026-12-27T08:36:17.375557+00:00`
- **Total Mutants**: `18`
- **Detected (Caught)**: `18/18` (**100.0%**)
- **Threshold**: `>= 90.0%` — **PASS**

| ID | Milestone | Target Module | Injected Defect | Verdict | Caught By |
| :--- | :---: | :--- | :--- | :---: | :--- |
| MUT-01 | M1 | `app/upload/resumable.py` | Assemble chunks in reverse index order instead of strict 0..N-1 order | **KILLED** | `FAILED tests/test_outputs.py::test_13_m1_resumable_session_and_inorder_complete` |
| MUT-02 | M1 | `app/upload/resumable.py` | Skip per-chunk SHA-256 integrity verification | **KILLED** | `FAILED tests/test_outputs.py::test_16_m1_bad_chunk_sha256_rejected_400 - asse...` |
| MUT-03 | M1 | `app/upload/resumable.py` | Skip duplicate chunk idempotent deduplication and conflict 409 check | **KILLED** | `FAILED tests/test_outputs.py::test_15_m1_chunk_upload_idempotent_dedup_and_conflict_409` |
| MUT-04 | M1 | `app/upload/resumable.py` | Silently skip missing chunks during complete instead of returning HTTP 409 | **KILLED** | `FAILED tests/test_outputs.py::test_17_m1_missing_chunk_complete_returns_409` |
| MUT-05 | M1 | `app/upload/resumable.py` | Skip final assembled SHA-256 verification (422) | **KILLED** | `FAILED tests/test_outputs.py::test_18_m1_final_assembled_sha256_mismatch_returns_422` |
| MUT-06 | M2 | `app/media/abr_packager.py` | Use math.floor instead of math.ceil for RFC 8216 EXT-X-TARGETDURATION | **KILLED** | `FAILED tests/test_outputs.py::test_20_m2_targetduration_rfc8216_ceil_invariant` |
| MUT-07 | M2 | `app/media/abr_packager.py` | Omit #EXT-X-ENDLIST terminator from media playlists | **KILLED** | `FAILED tests/test_outputs.py::test_22_m2_media_playlist_has_exact_extinf_segments_and_endlist` |
| MUT-08 | M2 | `app/media/abr_packager.py` | Sort master playlist renditions ascending instead of descending bandwidth | **KILLED** | `FAILED tests/test_outputs.py::test_21_m2_master_playlist_sorted_bandwidth_descending_with_codecs` |
| MUT-09 | M2 | `app/media/abr_packager.py` | Drop #EXT-X-MEDIA subtitle linkage and SUBTITLES group attribute in master.m3u8 | **KILLED** | `FAILED tests/test_outputs.py::test_29_m3_subtitles_auto_linked_into_abr_master_playlist` |
| MUT-10 | M3 | `app/subtitle/vtt_sync.py` | Drop cues with shifted start_ms < 0 instead of clamping start to 00:00:00.000 | **KILLED** | `FAILED tests/test_outputs.py::test_26_m3_webvtt_negative_offset_clamps_start_to_zero` |
| MUT-11 | M3 | `app/subtitle/vtt_sync.py` | Keep cues with shifted end_ms <= 0 alive instead of dropping them | **KILLED** | `FAILED tests/test_outputs.py::test_27_m3_webvtt_negative_offset_drops_nonpositive_end_cues` |
| MUT-12 | M3 | `app/subtitle/vtt_sync.py` | Skip deterministic overlapping WebVTT cue repair | **KILLED** | `FAILED tests/test_outputs.py::test_28_m3_webvtt_overlap_repair_monotonic_non_overlapping` |
| MUT-13 | M3 | `app/subtitle/vtt_sync.py` | Accept headerless WebVTT text instead of enforcing strict WEBVTT header (400) | **KILLED** | `FAILED tests/test_outputs.py::test_30_m3_malformed_webvtt_rejected_400 - asse...` |
| MUT-14 | M4 | `app/scheduler/priority_dag.py` | Schedule FIFO by created_at_ms instead of priority preemption | **KILLED** | `FAILED tests/test_outputs.py::test_31_m4_priority_preemption_runs_higher_priority_first` |
| MUT-15 | M4 | `app/scheduler/priority_dag.py` | Ignore depends_on DAG readiness gating when claiming jobs | **KILLED** | `FAILED tests/test_outputs.py::test_32_m4_dag_dependencies_block_downstream_until_parent_completes` |
| MUT-16 | M4 | `app/scheduler/priority_dag.py` | Bypass circular dependency detection in DAG edge updates | **KILLED** | `FAILED tests/test_outputs.py::test_33_m4_circular_dag_dependency_rejected_400` |
| MUT-17 | M4 | `app/scheduler/priority_dag.py` | Use linear backoff (base * attempt) instead of exponential backoff (base * 2^(attempt-1)) | **KILLED** | `FAILED tests/test_outputs.py::test_34_m4_exponential_backoff_retry_and_eventual_recovery` |
| MUT-18 | M4 | `app/scheduler/priority_dag.py` | Never transition exhausted retries into dead_letter state | **KILLED** | `FAILED tests/test_outputs.py::test_35_m4_retry_exhaustion_transitions_to_dead_letter` |
