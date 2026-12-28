# TTS Studio Documentation & Architecture Index

All repository documentation follows public-repository hygiene rules (zero personal machine topology, real Tailscale domains, or local user paths; see [../AGENTS.md](../AGENTS.md)).

## Steering & Precedence Hierarchy

1. **[../FOCUS.md](../FOCUS.md)** — `Now / Keep / Parked` priority steering wheel and architectural boundaries.
2. **Root & Domain `AGENTS.md` Guides** — Step-in operational contracts and module maps:
   - **[../AGENTS.md](../AGENTS.md)** — Repo-wide commands, OpenAPI contract sync, hygiene, and anti-ratchet gates.
   - **[../core/AGENTS.md](../core/AGENTS.md)** — FastAPI gateway (`ttsapi/routes/`), Pydantic schemas (`ttsapi/schemas/`), `OWNED` library lock, worker subprocesses, and Colab pool.
   - **[../web/AGENTS.md](../web/AGENTS.md)** — React 19 + Zustand (`src/store/`) workbench, `/ui/` routing, `schema.d.ts` codegen, and zero-backend `/ui/?preview=1` mode.
   - **[../mac/AGENTS.md](../mac/AGENTS.md)** — SwiftUI 6 macOS client, `StudioStore` extensions, local/remote control lifecycle, and `generate_project.rb` Xcode parity.
3. **User & Operator Guides**:
   - **[../README.md](../README.md)** — Quick start (Homebrew Cask, Docker, source install) and overview.
   - **[../core/README.md](../core/README.md)** — Library disk layout, environment variables, LAN worker pairing, and HTTP API groups.
   - **[../core/ttsapi/compute/colab/README.md](../core/ttsapi/compute/colab/README.md)** — Google Colab GPU account pool, hot-VM commit reuse, and metering internals.
   - **[../web/README.md](../web/README.md)** — Web dev server, `/ui/?preview=1` offline preview, build, and Playwright regression scripts.
   - **[../mac/README.md](../mac/README.md)** — macOS client build, shortcuts, and XCTest execution.
4. **Shared Wire Contract**:
   - **[../api/openapi.json](../api/openapi.json)** — OpenAPI 3.1 snapshot exported from `core/ttsapi/gateway.py` (`make gen-api` / `make check-api-sync`).
