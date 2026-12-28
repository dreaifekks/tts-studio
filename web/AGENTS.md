# `web/` — Frontend Workbench & UX Contracts

React 19 + Vite 8 + TypeScript 5.9 SPA using Zustand 5 and Recharts. Served by `core/` under the `/ui/` base path with same-origin API calls.

## Contracts & Generated Types

- **OpenAPI schema**: `src/api/schema.d.ts` is generated from `../api/openapi.json` via `npm run gen:api` — never edit it by hand. Shared app-level aliases live in `src/api/types.ts`.
- **Base path & routing**: Preserve `base: '/ui/'` in `vite.config.ts` and deep-link route handling in `src/store/state.ts` (`generate`, `works`, `characters/{versions|refs|blind|stats}`, `training`, `settings/{general|library|compute|cloud}`). Keep `src/store.ts` as a thin re-export barrel preserving all public hooks, actions, constants, and types.
- **Offline preview mode (`?preview=1`)**: Activate strictly on `new URLSearchParams(window.location.search).get('preview') === '1'` (`src/preview/index.ts`). Preview mode runs 100% in-memory with zero network `fetch` calls, simulated job progress, and valid silent PCM WAV playback (`src/preview/wav.ts`). Keep fixtures in `src/preview/fixtures.ts` sanitized and free of personal filesystem paths.

## Module Map

- `src/api/`: HTTP client, retry-after `503` loop, `SSEParser`, `follow()` job stream, and OpenAPI types (`client.ts`, `types.ts`, `schema.d.ts`).
- `src/store/`: Modular Zustand store slices (`types.ts`, `engines.ts`, `state.ts`, `connection.ts`, `prefs.ts`, `composer.ts`, `jobsAndMedia.ts`, `works.ts`, `trainingAndBlind.ts`), re-exported via `src/store.ts`. Keep every module focused and under `500` LOC (production ceiling `<= 1,200` LOC).
- `src/preview/`: Zero-backend `?preview=1` runtime (`index.ts`), sanitized fixtures (`fixtures.ts`), and pure WAV generator (`wav.ts`).
- `src/pages/`: Five workbench areas (`Generate.tsx`, `History.tsx`, `Works.tsx`, `AddToWork.tsx`, `Characters.tsx`, `Models.tsx`, `References.tsx`, `Blind.tsx`, `Stats.tsx`, `Training.tsx`, `Settings.tsx`, `SettingsCompute.tsx`, `AddDevice.tsx`, `Debug.tsx`).
- `src/audio.ts`, `src/compute.tsx`, `src/planner.ts`, `src/display.ts`, `src/versions.ts`, `src/blind.ts`, `src/components.tsx`, `src/a11y.ts`, `src/hooks.ts`: Shared media, compute planning, formatting, and UI primitives.

## Frontend Verification & Testing Rules

- Verify changes with:
  - `npm run typecheck` (`tsc -b`)
  - `npm run lint` (`oxlint src` — target `0` warnings and `0` errors)
  - `npm test` (offline Node tests in `e2e/blind-title.test.ts` and `tests/*.test.ts`)
  - `npm run build`
  - `node --check` on Playwright scripts under `e2e/**/*.mjs`
- **No cement tests**: Never use `readFileSync` to scan `src/` source text from tests. Extend existing domain test files (`tests/store.test.ts`, `tests/api-and-preview.test.ts`, `e2e/composer-prefs.mjs`, `e2e/works-and-training.mjs`, `e2e/live/*.mjs`) rather than creating phase/round-named fragment files (`stage*`, `round*`, `phase*`, `*-r2*`). Keep test files `<= 1,500` LOC.
- **State invariants**: Route persistent browser preferences through `save()` / `saveString()` in `src/store/state.ts`. Serialize character `prefs` PATCH writes per slug (`src/store/prefs.ts`) and keep `useEffect` hooks strictly for async loading with cancellation guards (avoid synchronous `setState` resets inside effects).
