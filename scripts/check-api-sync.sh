#!/usr/bin/env bash
set -euo pipefail

# Verifies:
# 1. Core FastAPI live OpenAPI specification matches api/openapi.json across all paths,
#    methods, parameters, request/response schemas, field types, required arrays, enums, and defaults
#    (normalizing only volatile git version info and minor FastAPI/Pydantic JSON-Schema dialect keys).
# 2. web/src/api/schema.d.ts matches `openapi-typescript api/openapi.json` byte-for-byte.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON:-python3}"

TMP_DATA="$(mktemp -d "${TMPDIR:-/tmp}/tts-api-sync.XXXXXX")"
TMP_DTS=""
cleanup() {
  rm -rf "$TMP_DATA"
  if [[ -n "$TMP_DTS" ]]; then
    rm -f "$TMP_DTS"
  fi
}
trap cleanup EXIT

TTSAPI_DATA_DIR="$TMP_DATA" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$ROOT_DIR/core" "$PYTHON_BIN" - <<'PY'
import copy
import json
import sys
from pathlib import Path
from ttsapi.gateway import app

saved = json.loads(Path("api/openapi.json").read_text(encoding="utf-8"))
live = app.openapi()


def normalize_node(node):
    if isinstance(node, dict):
        out = {k: normalize_node(v) for k, v in node.items()}
        if out.get("type") == "object" and out.get("additionalProperties") is True and "properties" not in out:
            out.pop("additionalProperties", None)
        if out.get("type") == "string" and out.get("contentMediaType") == "application/octet-stream":
            out.pop("contentMediaType", None)
            out.setdefault("format", "binary")
        return out
    if isinstance(node, list):
        return [normalize_node(item) for item in node]
    return node


def normalize_spec(spec):
    s = normalize_node(copy.deepcopy(spec))
    s.setdefault("info", {})["version"] = "0.0.0"
    val_props = s.get("components", {}).get("schemas", {}).get("ValidationError", {}).get("properties")
    if isinstance(val_props, dict):
        val_props.pop("ctx", None)
        val_props.pop("input", None)
    return s


def collect_diffs(a, b, path="", out=None):
    if out is None:
        out = []
    if len(out) >= 25:
        return out
    if type(a) is not type(b):
        out.append(f"{path}: type {type(a).__name__}({a!r}) != {type(b).__name__}({b!r})")
        return out
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            sub = f"{path}.{k}" if path else k
            if k not in a:
                out.append(f"{sub}: missing in api/openapi.json (live has {b[k]!r})")
            elif k not in b:
                out.append(f"{sub}: present in api/openapi.json ({a[k]!r}) but missing from live gateway")
            else:
                collect_diffs(a[k], b[k], sub, out)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append(f"{path}: list length {len(a)} != {len(b)} ({a!r} vs {b!r})")
        for idx, (x, y) in enumerate(zip(a, b)):
            collect_diffs(x, y, f"{path}[{idx}]", out)
    elif a != b:
        out.append(f"{path}: saved {a!r} != live {b!r}")
    return out


ns = normalize_spec(saved)
nl = normalize_spec(live)
diffs = collect_diffs(ns, nl)
if diffs:
    print("OPENAPI SYNC CHECK FAILED (run `make gen-api`):", file=sys.stderr)
    for d in diffs:
        print(" ", d, file=sys.stderr)
    sys.exit(1)

print(
    f"check-api-sync (core <-> api/openapi.json): OK "
    f"({len(nl.get('paths', {}))} paths, {len(nl.get('components', {}).get('schemas', {}))} schemas deep-matched)"
)
PY

OPENAPI_TS="$ROOT_DIR/web/node_modules/.bin/openapi-typescript"
if [[ ! -x "$OPENAPI_TS" ]]; then
  if command -v openapi-typescript >/dev/null 2>&1; then
    OPENAPI_TS="$(command -v openapi-typescript)"
  else
    echo "OPENAPI SYNC CHECK FAILED: openapi-typescript not found (run 'npm --prefix web ci' first)." >&2
    exit 1
  fi
fi

TMP_DTS="$(mktemp "${TMPDIR:-/tmp}/tts-schema.XXXXXX.d.ts")"
"$OPENAPI_TS" "$ROOT_DIR/api/openapi.json" -o "$TMP_DTS" >/dev/null
if ! cmp -s "$ROOT_DIR/web/src/api/schema.d.ts" "$TMP_DTS"; then
  echo "OPENAPI SYNC CHECK FAILED: web/src/api/schema.d.ts is out of date; run 'make gen-api'." >&2
  diff -u "$ROOT_DIR/web/src/api/schema.d.ts" "$TMP_DTS" | head -n 40 >&2 || true
  exit 1
fi
echo "check-api-sync (api/openapi.json <-> web/src/api/schema.d.ts): OK"
