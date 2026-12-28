# TTS Studio (`dreaifekks/tts-studio`)

Multi-surface GPT-SoVITS voice synthesis, evaluation, work arrangement, and training workbench (`github.com/dreaifekks/tts-studio`, Apache-2.0, default branch `master`). Python FastAPI control plane & compute workers (`core/`), React 19 + TypeScript + Vite SPA (`web/`), and native SwiftUI 6 macOS client (`mac/`).

Read **[FOCUS.md](FOCUS.md)** first for current priorities (`Now / Keep / Parked`), and open the matching domain guide below before modifying code or contracts.

## Domain Guidance (Step-In Routing)

- **Python Core, Library & Compute/Colab Dispatch (`core/`)**: Read **[core/AGENTS.md](core/AGENTS.md)** (`gateway.py` shell + `ttsapi/routes/*`, `ttsapi/schemas/*` single schema source, `OWNED` library write lock, subprocess/LAN/Colab boundaries, and `pytest` tiers).
- **Web SPA & Offline Preview Workbench (`web/`)**: Read **[web/AGENTS.md](web/AGENTS.md)** (`/ui/` base path, `src/store/*` modular Zustand slices, `npm run gen:api` OpenAPI types, and zero-backend `/ui/?preview=1` preview runtime).
- **Native macOS SwiftUI Client (`mac/`)**: Read **[mac/AGENTS.md](mac/AGENTS.md)** (Swift 6 strict concurrency, `@MainActor @Observable` `StudioStore` extensions, local vs remote controller lifecycle, `ContractTests`, and `generate_project.rb` Xcode project sync).
- **Documentation & Contract Index (`docs/`, `api/`)**: See **[docs/README.md](docs/README.md)**.

## Commands

Prefer `Makefile` targets (aligned with `.github/workflows/ci.yml`), or run the underlying toolchains directly:

```sh
make check              # full fast gate: privacy, test-health, shell syntax, api-sync, core unit tests, web lint/test/build
make test-core          # pytest core/tests/unit core/tests/colab_sim (CPU-only, no PyTorch required)
make test-web           # oxlint (0 warnings) + tsc -b + offline node unit tests
make build-web          # tsc -b && vite build (outputs web/dist/ under /ui/)
make gen-api            # export normalized api/openapi.json from core & regenerate web/src/api/schema.d.ts
make check-api-sync     # verify core routes/schemas <-> api/openapi.json <-> web/src/api/schema.d.ts sync
make mac-project        # regenerate mac/TTSStudio.xcodeproj via ruby mac/script/generate_project.rb (macOS)
make test-mac           # xcodebuild Debug test suite for mac/TTSStudio.xcodeproj (macOS)
make check-privacy      # REQUIRED before commit; scans staged Git index blobs & untracked files
make check-test-health  # REQUIRED before commit; enforces LOC ceilings, anti-fragment naming & pbxproj parity
make check-attribution  # checks BASE..TIP commits for clean human Git authorship & trailers
```

## Global Rules (Engineering, Contracts & Hygiene)

- **OpenAPI Contract Discipline (`api/openapi.json`)**:
  - `core/ttsapi/schemas/` + `core/ttsapi/routes/` define the authoritative HTTP/SSE contract exported to `api/openapi.json`.
  - After changing any Core route or Pydantic schema, run `make gen-api` (updating `api/openapi.json` and `web/src/api/schema.d.ts`), update corresponding Swift Codable models in `mac/Models/{APIModels,ComputeModels}.swift` + `mac/Tests/ContractTests.swift`, and verify `make check-api-sync`. Never hand-edit `web/src/api/schema.d.ts`.
- **Public Repo Hygiene (Apache-2.0)**:
  - Every commit MUST pass `make check-privacy` and `make check-attribution`. Never commit personal usernames, local home paths, real Tailscale IPs or `*.ts.net` domains, personal emails, credentials, or runtime data. Use sanitized placeholders (`studio-host`, `worker-host`, `studio-host.example.ts.net`, `user@example.com`, `/Users/demo`, RFC 5737 / `100.64.0.x` test IPs).
  - Keep human Git authorship clean with zero AI assistant names in author/committer fields or `Co-authored-by` trailers.
- **Anti-Ratchet Code & Test Discipline**:
  - Follow Conventional Commits on `master` (never rename `master` to `main`, and never push, tag, or publish releases without explicit user instruction).
  - **File Size Ceilings**: Keep production files `<= 1,200` LOC (excluding generated `web/src/api/schema.d.ts`) and test files `<= 1,500` LOC. Split growing domains into cohesive sibling modules rather than monoliths or tiny `<50` LOC utility fragments.
  - **Behavioral Domain Tests over Cement**: Place all Python tests under `core/tests/` (never inside `core/ttsapi/`). Consolidate tests into behavior-named domain suites — never create phase/round/ticket-named fragment files (`Stage2*`, `Round3*`, `test_stage4_*`, `*-r2*`) and never `readFileSync`-scan `web/src/` source text in frontend tests (enforced by `make check-test-health`).
  - **Xcode Project Parity**: Whenever adding, removing, or renaming `.swift` files under `mac/`, regenerate `mac/TTSStudio.xcodeproj` via `make mac-project` (`ruby mac/script/generate_project.rb`) so `make check-test-health` and Xcode stay in sync.
