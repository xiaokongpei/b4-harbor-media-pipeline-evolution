#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"

TMP_WS="$(mktemp -d "${TMPDIR:-/tmp}/harbor_media_mut.XXXXXX")"
trap 'rm -rf "$TMP_WS"' EXIT

cp -R "$ROOT/environment" "$TMP_WS/oracle_ws"
WORKSPACE_DIR="$TMP_WS/oracle_ws" bash "$ROOT/solution/solve.sh"

echo "=== Running Milestone Checkpoints M1-M4 ==="
"$PYTHON_BIN" - "$ROOT" "$TMP_WS/oracle_ws" "$PYTHON_BIN" <<'PY'
import datetime, json, os, pathlib, subprocess, sys
root, ws, py = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
report = {"generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "milestones": []}
for m in ["m1", "m2", "m3", "m4"]:
    proc = subprocess.run(
        [py, str(root / f"milestones/checkpoints/check_{m}.py")],
        env=dict(os.environ, WORKSPACE_DIR=ws),
        capture_output=True,
        text=True,
    )
    last = (proc.stdout.strip().splitlines() or [""])[-1]
    print(f"  {m.upper()}: exit={proc.returncode} | {last}")
    report["milestones"].append({"milestone": m.upper(), "exit_code": proc.returncode, "passed": proc.returncode == 0, "summary": last})
    if proc.returncode != 0:
        print(proc.stdout, proc.stderr)
        raise SystemExit(1)
(root / "verification/milestone_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

echo ""
echo "=== Running 18-Mutant Mutation Suite ==="
PYTHON_BIN="$PYTHON_BIN" "$PYTHON_BIN" "$ROOT/verification/run_mutation_test.py"
