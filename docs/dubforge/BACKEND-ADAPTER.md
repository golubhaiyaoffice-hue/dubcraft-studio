# DubForge backend adapter

The Rust adapter starts `scripts/backend.py` on an ephemeral loopback port. It selects the interpreter from `DUBFORGE_PYTHON`, the repository's `.venv`, or the system Python, in that order. Use Python 3.11 or later with `backend/requirements.txt` and FFmpeg/FFprobe on PATH.

Prepare routes run from `backend/forge/prepare_api.py`. Media extraction, UVR separation, SenseVoice/WhisperX and MOSS adapters, segmentation, and project metadata use the modules in `backend/forge`. The UVR, SenseVoice, alignment and MOSS installations supply their own runtime dependencies and installed model files. Copy `backend/configs/default.toml` to `data/prepare.toml` and fill in the paths for those installations, or set `FORGE_CONFIG` to an existing configuration. The MOSS runner discovers the installed model package from its Python environment, a sibling `repo` directory, or `AG_MOSS_REPO`.

Prepare, Casting, AI Visual, and Script & Dub use the repository-local service. The production routes are registered by `backend/forge/production_api.py`, using Prepare’s job coordinator and the existing project, dialogue, artifact, and history stores. The local config selects installed engine runtimes and model weights. Those assets can remain outside the repo. The optional `DUBFORGE_LEGACY_SOURCE` mount serves unrelated standalone legacy routes when configured.

Project and Voice Library roots belong to this fork. Default storage is data/projects and data/voices. Tests can set DUBFORGE_STUDIO_DATA to an absolute path under qa. The Python host locks each data root against multiple child servers. Local model availability and ownership are checked by the existing backend. Engine operations and status polling run on workers. Project opening and workspace switches consume completed responses in the native application.

| Operation | Existing API |
| --- | --- |
| Home and jobs | GET /api/projects, GET /api/jobs |
| Project creation and controls | POST /api/projects, POST /api/projects/{slug}/settings |
| Media, separation, transcript and stable IDs | POST /api/projects/{slug}/stages/{stage}/run |
| Speaker mapping and voices | GET /api/projects/{slug}/segments, GET/POST speaker and voice-assignment routes, GET /api/voice-library |
| Visual analysis | GET/POST /api/projects/{slug}/analysis/visual, PUT analysis/visual/{id}/range, POST analysis/cancel |
| Script exchange and edits | POST script/exchange/export, script/exchange/validate, script/exchange/save, PUT script/line/{line_id} with expected revision |
| Generation and take history | tts/generate, tts/regenerate and takes/{line_id}/history routes |
| Edit handoff | Native FilmCraft media import and audio-only timeline placement at source ticks |
| Engine status and supported model lifecycle | /api/asr/engines, /api/tts/engines, /api/models/runtime |

QA project copies may refer to shared source files or model assets, which are read in place. Native projects and all test exports live in this fork. FFmpeg and FFplay are used for review-waveform caching and the separate take-audition player.

See [Native pipeline verification](NATIVE-PIPELINE-VERIFICATION.md) for source migration, runtime setup and Windows QA evidence.
