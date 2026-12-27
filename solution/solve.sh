#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -n "${WORKSPACE_DIR:-}" ]; then
  TARGET_DIR="$WORKSPACE_DIR"
elif [ -d "/workspace/app" ]; then
  TARGET_DIR="/workspace"
elif [ -d "$SCRIPT_DIR/../environment/app" ]; then
  TARGET_DIR="$(cd "$SCRIPT_DIR/../environment" && pwd)"
else
  echo "ERROR: Target workspace 'app/' not found. Set WORKSPACE_DIR to the environment directory." >&2
  exit 1
fi

cp "$SCRIPT_DIR/patch_files/app/upload/resumable.py" "$TARGET_DIR/app/upload/resumable.py"
cp "$SCRIPT_DIR/patch_files/app/media/abr_packager.py" "$TARGET_DIR/app/media/abr_packager.py"
cp "$SCRIPT_DIR/patch_files/app/subtitle/vtt_sync.py" "$TARGET_DIR/app/subtitle/vtt_sync.py"
cp "$SCRIPT_DIR/patch_files/app/scheduler/priority_dag.py" "$TARGET_DIR/app/scheduler/priority_dag.py"
cp "$SCRIPT_DIR/patch_files/app/api/main.py" "$TARGET_DIR/app/api/main.py"

echo "Applied oracle media evolution solution (M1-M4) to $TARGET_DIR/app"
