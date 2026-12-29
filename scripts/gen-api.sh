#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON:-python3}"

TMP_DATA="$(mktemp -d "${TMPDIR:-/tmp}/tts-gen-api.XXXXXX")"
trap 'rm -rf "$TMP_DATA"' EXIT

TTSAPI_DATA_DIR="$TMP_DATA" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$ROOT_DIR/core" "$PYTHON_BIN" - <<'PY'
import json
from pathlib import Path
from ttsapi.gateway import app


def normalize_node(node):
    if isinstance(node, dict):
        out = {k: normalize_node(v) for k, v in node.items()}
        if out.get("type") == "string" and out.get("contentMediaType") == "application/octet-stream":
            out.pop("contentMediaType", None)
            out.setdefault("format", "binary")
        return out
    if isinstance(node, list):
        return [normalize_node(item) for item in node]
    return node


spec = normalize_node(app.openapi())
# Normalize info.version in the checked-in snapshot so unrelated commits do not dirty api/openapi.json.
spec.setdefault("info", {})["version"] = "0.0.0"
Path("api/openapi.json").write_text(
    json.dumps(spec, ensure_ascii=False, separators=(",", ":")),
    encoding="utf-8",
)
PY

npm --prefix "$ROOT_DIR/web" run gen:api
echo "gen-api: updated api/openapi.json and web/src/api/schema.d.ts"
