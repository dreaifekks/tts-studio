#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON:-python3}"

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$ROOT_DIR/core" "$PYTHON_BIN" - <<'PY'
import json
from pathlib import Path
from ttsapi.gateway import app

spec = app.openapi()
# Normalize info.version in the checked-in snapshot so unrelated commits do not dirty api/openapi.json.
spec.setdefault("info", {})["version"] = "0.0.0"
Path("api/openapi.json").write_text(
    json.dumps(spec, ensure_ascii=False, separators=(",", ":")),
    encoding="utf-8",
)
PY

npm --prefix "$ROOT_DIR/web" run gen:api
echo "gen-api: updated api/openapi.json and web/src/api/schema.d.ts"
