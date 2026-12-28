# TTS Studio · Active Focus & Priority Steering

Multi-surface voice synthesis, evaluation, arrangement, and fine-tuning workbench for [GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS) (`github.com/dreaifekks/tts-studio`, Apache-2.0, default branch `master`): FastAPI control plane (`core/`), React 19 + Vite SPA (`web/`), and native SwiftUI 6 macOS client (`mac/`).

## `Now` — Local-First Multi-Surface Workbench & Anti-Ratchet Velocity

- **Transparent folder-native library**: Keep characters, references, datasets, weights, evaluations, blind tests, and multi-line works stored as inspectable files inside a single folder (`library.json` + JSON/WAV/FLAC/TAR assets) compatible with local disks and cloud-synced directories, guarded by single-owner write checks (`OWNED` -> `409 library_not_owned` / `/library/claim`).
- **Thin control plane & decoupled UI development**: `core/ttsapi/gateway.py` stays a lightweight HTTP/SSE orchestrator with zero direct PyTorch/GPU imports in the gateway process. Both `core` tests (`core/requirements/test.txt`) and `web` development (`/ui/?preview=1` zero-backend preview mode) run fast without a live `GPT-SoVITS` or CUDA installation.
- **Cohesive modules & pragmatic cleanup**: Keep production source files `<= 1,200` LOC and test files `<= 1,500` LOC across Python, TypeScript, and Swift. When refactoring or evolving behavior, update outdated helpers or tests directly in touched modules instead of stacking compatibility shims.

## `Keep` — Preserved Seams (Maintain, Do Not Over-Engineer)

- **Three-tier compute dispatch (`local` · `LAN worker` · `Google Colab GPU pool`)**: Preserve one-line LAN worker pairing (`pair.py` / `enroll.py`, SHA-256 input cache, Wake-on-LAN) and ephemeral Colab VM execution (`core/ttsapi/compute/colab/` + `core/colab/vm_*.py` subset tar upload, hot-VM commit reuse, and metered account pool).
- **Pinned upstream engine seam**: Keep `RVC-Boss/GPT-SoVITS@bf81cdb` + `core/patches/gptsovits-bf81cdb.patch` (and optional V5 runtime directory) isolated behind worker subprocesses (`engine_worker.py`, `scorer_worker.py`, `train_runner.py`).
- **Fast single-VM CI & thin release layering**: Keep `.github/workflows/ci.yml` on a single fast Linux VM (`<= 10m`) and preserve `Dockerfile.retag` fast release layering when engine dependencies are unchanged.

## `Parked` — Frozen Non-Goals

- **Multi-tenant public SaaS auth / RBAC / billing**: TTS Studio runs on loopback or trusted LAN/CGNAT networks (`settings.ALLOWED_NETS`); do not add multi-user account tables or auth middleware layers.
- **Opaque monolithic asset database**: Do not replace the transparent folder library with an opaque binary blob store.
- **Bundled heavy ML weights in Git or `.dmg`**: Base models and Python runtimes are provisioned on demand by `core/scripts/install_*.sh` / `CoreInstaller.swift` with SHA-256 verification.

## Precedence

`FOCUS.md` -> root & domain `AGENTS.md` ([AGENTS.md](AGENTS.md), [core/AGENTS.md](core/AGENTS.md), [web/AGENTS.md](web/AGENTS.md), [mac/AGENTS.md](mac/AGENTS.md)) -> [docs/README.md](docs/README.md) & component `README.md` files.
