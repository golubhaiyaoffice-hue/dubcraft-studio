# DubCraft Studio v0.1.0-alpha.2 — Windows install guide

Experimental test build. It is a pre-release, not a stable product, and it is not a clean-PC
installer. Do not use it for production work.

## Requirements

- Windows 10 or 11, x64.
- Python 3.11 or newer on `PATH` (or set `DUBFORGE_PYTHON` to a full interpreter path).
- FFmpeg and FFprobe on `PATH` (or set `FORGE_FFMPEG` / `FORGE_FFPROBE`).
- A writable folder for the app and its data.
- Network access for the first backend dependency install and for any model you choose to download.
- GPU models require a compatible NVIDIA driver; the development checkpoint was tested on an
  RTX 5080. CPU-only execution is not a supported fallback for GPU adapters.

## Install

1. Download `DubCraft-Studio-Windows-x64.zip` and `SHA256SUMS.txt` from the release.
2. Verify the ZIP before extracting:

   ```powershell
   Get-FileHash .\DubCraft-Studio-Windows-x64.zip -Algorithm SHA256
   ```

3. Extract the ZIP to a new, writable folder. Do not run it from inside the ZIP.
4. Open PowerShell in that folder and install the backend dependencies into the package-local
   environment:

   ```powershell
   .\setup-dubforge-alpha.ps1 -Install
   ```

   If the interpreter already has the requirements, launch directly. The app also uses a
   package-local `.venv` when one exists.
5. Launch `DubCraft.exe`. The backend starts automatically on loopback and the native UI opens.

## Model Manager

Open **Models** in the title bar. The Model Manager has Overview, Available, Installed, Queue,
Runtime, Cloud and Advanced tabs.

- **Available** lists the supported models with size, VRAM guidance, licence and runtime kind.
  Accept a licence where required, then choose **Install** (downloads pinned files and verifies
  SHA-256) or **Import existing…** (reuses files already on disk without moving them).
- **Installed** shows what is recorded in the installation ledger. **Verify files & runtime**
  checks file hashes and provider imports; it is not an inference test.
- **Queue** shows progress, speed, ETA and pause/resume/cancel/retry controls.
- Catalog-only entries are shown honestly and cannot be installed.

Model weights and model-specific runtimes are not bundled. A model is never marked Ready by this
build's health check; real inference is currently exercised through the studios.

## Known limitations in alpha.2

- Automatic Python, FFmpeg and VC++ installation/bootstrap is **not** included or verified.
  Python 3.11+ and FFmpeg must be supplied by the tester.
- The native folder picker for model import must be operated manually; it is not automated.
- The model health check verifies files and runtime imports only. There is no inference health
  test recorded in the ledger.
- Clean-PC installation has not been verified on an independent machine.
- Packaging is reproducible from the committed script but no code-signing certificate is applied.
- Some language/environment combinations and every provider were not exercised in this build.

## Data and privacy

The package contains no model weights, no owner projects, no generated audio and no credentials.
Projects and models live under the extracted package's `data` folder (or `DUBFORGE_STUDIO_DATA`).
Model imports remain at their original external location; the app does not move or delete them.

## Uninstall

Close the app, remove the extracted folder, and delete any data folder you created. Imported
external models are untouched.
