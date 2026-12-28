# `mac/` — SwiftUI 6 Native macOS Client (`TTSStudio`)

Native macOS desktop client (`MACOSX_DEPLOYMENT_TARGET = 27.0`, `SWIFT_VERSION = 6.0`, `SWIFT_STRICT_CONCURRENCY = complete`) built with SwiftUI 6 and Observation. Read root [../FOCUS.md](../FOCUS.md) and [../AGENTS.md](../AGENTS.md) before modifying client behavior.

## Verification & Project Generation

- Regenerate the Xcode project whenever adding, removing, or renaming `.swift` files under `App/`, `Models/`, `Services/`, `Stores/`, `Views/`, or `Tests/`:
  - `ruby mac/script/generate_project.rb`
- Syntax-check shell helpers:
  - `bash -n mac/script/*.sh`
- Run the unit test suite on macOS:
  - `xcodebuild test -project mac/TTSStudio.xcodeproj -scheme TTSStudio -destination 'platform=macOS'`

## Native Client Contracts

- **Local Control vs Remote Control Modes**: `StudioConnection` manages two runtime roles. Local control (`role == "control"`) runs against `http://127.0.0.1:<localPort>` with optional local lifecycle management via `CoreInstaller`. Remote control (`role == "client"`) targets a configured HTTP endpoint and supports optional Wake-on-LAN (`WakePacket`). Switching endpoints increments `APIClient.generation` and cancels stale in-flight requests so responses from a previous controller never overwrite state for the new one.
- **Swift 6 Strict Concurrency & Store Modularization**: State stores (`StudioStore`, `ComputeStore`, `WeightStore`, `BlindStore`, `ModelVersionStore`, `VersionStore`, `TaskPlanner`) are `@MainActor @Observable`. `StudioStore` keeps its stored properties, nested state types, `init`, `perform`, and core helpers in `Stores/StudioStore.swift`, with domain behavior split across sibling extensions (`StudioStore+Connection.swift`, `StudioStore+Generation.swift`, `StudioStore+Works.swift`, `StudioStore+References.swift`, `StudioStore+CharacterPrefs.swift`, `StudioStore+Training.swift`). Production Swift files stay `<= 1,200` LOC.
- **API Model Contract Invariant**: `Models/APIModels.swift` and `Models/ComputeModels.swift` are hand-maintained `Codable` + `Sendable` value types aligned with `api/openapi.json` and verified by `Tests/ContractTests.swift`. Do not overwrite them with automated codegen.
- **XCTest Organization**: Keep tests named by domain/behavior (not round/stage/phase numbers) and under `<= 1,500` LOC per file. Shared JSON fixtures live in `Tests/StudioFixtures.swift`.
