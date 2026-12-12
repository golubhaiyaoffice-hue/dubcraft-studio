# DubCraft Studio v0.1.0-alpha.2 — Experimental Test Build

This pre-release publishes the Model Manager development checkpoint for independent Windows
testing. It is not a stable release, it is not a clean-PC installer, and it must not be used for
production work.

## What is new since alpha.1

- Native **Model Manager** with Overview, Available, Installed, Queue, Runtime, Cloud and Advanced
  tabs, real install/import/test/verify/uninstall controls, licence acceptance, and live progress.
- A versioned declarative **model install manifest** (`backend/configs/models.registry.toml`)
  covering 13 supported model families: 9 installable, 2 import-only, 2 catalog-only. Every
  installable file has a pinned official HTTPS URL, exact size and SHA-256.
- Backend **install engine**: resolve → preflight → download → SHA-256 verify → safe finalisation →
  per-provider runtime → configuration binding → ledger → test. It supports resume, pause, cancel,
  retry, disk preflight, redirect/host allowlisting and backup/restore of replaced files.
- **Import existing** model installations from disk without moving or deleting the original files.
- Installation ledger and deep file verification; imported files are verified at their real paths.
- Native **first-run setup wizard** (packaged builds open it until setup is completed).
- Configuration is written automatically; no manual TOML editing is required for install/import.
- LFM3 now honours the configured model folder instead of only the Hugging Face cache.
- Real workflow verification recorded in the development checkpoint: the owner's existing
  KittenTTS2 bundle was imported (127 files), bound, verified, refreshed without an app restart,
  and used for real Hindi inference (3.52 s, 48 kHz mono WAV) on an RTX 5080.

## Known limitations

- Automatic Python/FFmpeg/VC++ bootstrap is **not included**. Python 3.11+ and FFmpeg/FFprobe must
  be supplied by the tester.
- The model test verifies files and runtime imports only; there is no inference health pass yet, so
  the Model Manager will keep showing "Installed · not tested" even after a successful studio take.
- The native folder picker for import is manual.
- `GET /api/models` still performs synchronous probes and can be slow on a cold cache.
- `paths.uvr_models` is still ignored by the separation adapter.
- Workspace model-change integration (deep links / no-restart propagation beyond Voice Studio) is
  incomplete.
- Clean-PC installation has not been verified on an independent machine.
- No code-signing certificate; Windows SmartScreen may warn about an unsigned executable.
- The package contains no model weights and cannot install every catalogued family automatically.

## Test focus

Please test on the second PC:

1. Extract and launch from a new folder; confirm the app opens and Settings → Local setup sees the
   backend.
2. Open Models; confirm the catalog and counts render, and that no Install button exists for
   catalog-only entries.
3. Import one model you already have (no download). Confirm ledger, config binding, Installed status
   and file verification.
4. If practical, download one small supported model and exercise pause/resume/cancel/retry.
5. Open Voice Studio, select an installed model, generate a short clip, and confirm the WAV.
6. Record any missing dependency, dialog, crash or misleading status with exact steps and logs.

Report results with the release tag and ZIP SHA-256. This build is for evaluation only.
