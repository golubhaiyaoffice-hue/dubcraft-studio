# DubCraft Studio

DubCraft Studio is a Windows-native dubbing, video explanation, and transcription application
built on the FilmCraft 0.20.1 editor. This private development checkpoint contains the native
Rust application, the local Python backend, and reproducible build inputs.

## Build and run on Windows

Install Git, GitHub CLI, Python 3.11, FFmpeg and FFprobe, and Visual Studio Build Tools
with **Desktop development with C++** and a Windows SDK. Put the two FFmpeg executables
on PATH. In PowerShell, use an account that has access to this private repository.

```powershell
gh auth login
gh auth setup-git
git clone --branch studio https://github.com/golubhaiyaoffice-hue/dubcraft-studio.git
cd dubcraft-studio
rustup default stable-x86_64-pc-windows-msvc
rustc --version
py -3.11 --version
ffmpeg -version
ffprobe -version
$python311 = py -3.11 -c "import sys; print(sys.executable)"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-dubforge-alpha.ps1 -Python $python311 -Install
cargo build --locked -p filmcraft
Copy-Item .\target\debug\filmcraft.exe .\target\debug\DubCraft.exe -Force
.\target\debug\DubCraft.exe
```

Install Rustup first if `rustup` is missing. The workspace requires Rust 1.95 or newer.
The first build fetches Cargo registry and pinned Git dependencies. DubCraft launches
the Python backend from `.venv` automatically. Open **Settings → Local setup** to verify
the backend, the writable data directory and FFmpeg. Keep the executable under the
checkout, or use the portable folder procedure in the [Windows Alpha guide](docs/dubforge/WINDOWS-ALPHA.md).

## Models and testing

The app can launch before models are installed. For FilmCraft's built-in optional speech downloads,
build with `cargo build --locked -p filmcraft --features whisper,neural-voices`. After copying
the rebuilt executable as above, use **Text → Transcribe** for Whisper or the native Text to
Speech panel's **Download natural voices** action. These downloads are separate from the
DubCraft workflow adapters and are optional.

For local DubCraft ASR, TTS, separation, or visual analysis, install the provider's compatible
runtime and weights separately. Start with [model setup](docs/dubforge/MODEL-ADAPTERS.md)
and the [adapter and hardware guide](docs/dubforge/handover/03-MODEL-AND-HARDWARE-ARCHITECTURE.md).
Copy `backend/configs/default.toml` to `data/prepare.toml` if you need to set adapter paths.
Use **Settings → Local setup** to select model storage and **Models** to check whether the
adapter recognizes the installation. Cloud provider credentials are configured locally in
the application's Models panel.

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest backend/tests -q
cargo test --locked -p filmcraft-ui-egui dubforge::
```

The baseline carries two known Voice Studio route inventory failures and one Explanation
test that expects HTTP 409 for an empty narration payload. See the
[baseline handoff](docs/context/06_tasks/github-development-baseline-2026-12-11.md).
Independent Windows installation and owner acceptance are separate checks.

## Project references

- [Master Goal](docs/dubforge/DUBFORGE-MASTER-GOAL.md)
- [Project context](docs/context/AGENTS.md) and [System Map](map/AGENTS.md)
- [Upstream FilmCraft overview](README.filmcraft.md)
- [Attribution](ATTRIBUTION.md), [notices](NOTICE), [MIT license](LICENSE-MIT),
  and [Apache 2.0 license](LICENSE-APACHE)
