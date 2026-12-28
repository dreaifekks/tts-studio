# `core/` — FastAPI Control Plane, Library Store & Compute Workers

Python FastAPI gateway (`ttsapi.*`), GPU/CPU worker subprocesses, and Colab VM runners (`core/colab/`). Read root [../FOCUS.md](../FOCUS.md) and [../AGENTS.md](../AGENTS.md) alongside [README.md](README.md) and [ttsapi/compute/colab/README.md](ttsapi/compute/colab/README.md).

## Core Backend Contracts

- **Single-Process Control Plane vs. Subprocess Workers**:
  - `ttsapi.gateway:app` never touches GPU/PyTorch directly. Inference, scoring, and training execute in isolated worker subprocesses (`engine_worker.py`, `scorer_worker.py`, `train_runner.py`), remote trusted-LAN workers (`compute/remote.py`, `compute/worker_api.py`), or Colab VMs (`colab/vm_run.py`).
  - Keep `gateway.py` as a thin app shell (lifespan, `guard` middleware, exception handlers, static `/ui/` mount, `listen`, `ensure_pool`, router mounting, and re-exported public symbols). Place endpoint logic in domain `APIRouter` modules under `ttsapi/routes/`.
- **Single Schema Source (`ttsapi/schemas/`)**:
  - Define all Pydantic request/response DTOs and literals exclusively under `ttsapi/schemas/` (`common_gen.py`, `system_catalog.py`, `train_weights.py`, `works_blind_jobs.py`, `compute_cloud.py`).
  - `ttsapi/models.py` is a pure re-export barrel preserving `from ttsapi.models import ...` and `models.Foo` compatibility.
  - Run OpenAPI export/equivalence checks whenever any route or schema changes so `../api/openapi.json` stays synchronized for Web and macOS clients.
- **`OWNED` Library Write Invariant (`ttsapi/routes/_deps.py`, `ttsapi/library/`)**:
  - Every endpoint that mutates the shared library MUST declare `dependencies=OWNED` (`Depends(owned)`) so ownership checks (`409 library_not_selected` / `409 library_not_owned`) execute at entry before mutating memory or enqueueing jobs.
  - Never add multi-tenant auth wrappers; network access is enforced by `guard` middleware against `settings.ALLOWED_NETS` (returning `403` on disallowed or non-IP client strings).
- **Safe Host Handling on `/install`**:
  - Validate the raw `Host` header directly against `HOSTNAME` (stripping `:port` only when at most one `:` is present) before embedding it in shell install scripts; fall back to `pair.mdns_host()` on malformed headers.
- **Public-Surface & Monkeypatch Seams**:
  - Preserve `from ttsapi.gateway import app, owned, catalog, refs, ensure_pool, listen` and `from ttsapi.models import *`.
  - Route handlers reference mutable/monkeypatchable control-plane attributes (`catalog`, `refs`, `datasets`, `dispatch`, `speeds`, `install_port`, `HOSTNAME`, `start_on`, `ready`, `blind_start`, `run_bench`, `colab_installed`, `install_colab`, `start_pool`, `ensure_pool`) via `gw.<name>` so in-process tests can patch `ttsapi.gateway`.

## Subdomain File Map

- `ttsapi/gateway.py` — App shell, lifespan, `guard` middleware, exception handlers, router mounting, `/ui/` mount, `listen`.
- `ttsapi/routes/` — Domain `APIRouter` modules:
  - `_deps.py` (`AudioId`, `WorkId`, `BlindId`, `ERRORS`, `owned`, `OWNED`)
  - `system_library.py` (`/health`, `/system/*`, `/library*`, `/models`, `/characters/*`, `/workers/*`)
  - `refs_synth.py` (`/refs*`, `/tts*`, `/compare*`)
  - `reviews_works.py` (`/audio/*`, `/history`, `/reviews*`, `/works*`)
  - `train_weights_blind.py` (`/datasets*`, `/train*`, `/runs/import`, `/weights*`, `/eval-sets`, `/blind*`)
  - `compute_cloud_jobs.py` (`/compute*`, `/devices/*`, `/install*`, `/cloud*`, `/plan`, `/bench`, `/jobs*`)
- `ttsapi/schemas/` — Domain Pydantic models re-exported by `ttsapi/models.py`.
- `ttsapi/library/` — Disk-backed library store, ownership lock, and SHA-256 helpers.
- `ttsapi/compute/` — Device registry, scheduler, dispatcher, enrollment, remote worker HTTP client/API, and `colab/` account pool & CLI adapter.
- `colab/` — Standalone VM scripts (`vm_lib.py`, `vm_pack.py`, `vm_setup.py`, `vm_run.py`, `timeline_report.py`) shipped to Colab runtimes.

## Test Harness Tiers

Keep all tests under `core/tests/` (never inside `core/ttsapi/`), name test files by behavior (never by phase/round), and keep production `.py <= 1,200` LOC and test `.py <= 1,500` LOC.

- **L0 — Pure Logic & Schema**: Deterministic unit tests for Pydantic validation, parameter normalization, OS/path helpers, dataset parsing, and scheduling (`tests/unit/`).
- **L1 — In-Process Gateway & Colab Fakes**: FastAPI `TestClient` against isolated temporary library directories and `tests/colab_fakes.py` (`FakeCLI`, `LoginCLI`), with zero GPU/network calls (`tests/unit/test_colab_vm.py`, `test_colab_login.py`, `test_colab_accounts.py`, `test_character_prefs.py`, `test_synth_formats.py`, `test_library.py`, `test_devices.py`, etc.).
- **L2 — Local Loopback VM Simulation & Keyring**:
  - `python -m pytest tests/unit tests/colab_sim` (requires `127.0.0.1:9880` free for `tests/colab_sim`).
  - `python -m unittest tests/colab_keyring/test_keyring.py` (run with the locked Colab CLI Python when testing OS keyring backend).
