"""HTTP surface for the standalone Voice Studio workspace.

Routes only validate input and delegate to ``forge.voice_studio``, which reuses
the existing TTS adapters, Voice Library and job registry. Registered after the
domain routers by ``prepare_api``.
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from pydantic import BaseModel, Field

from . import job_history, voice_studio
from .project import ProjectError


class ReferenceBody(BaseModel):
    source_path: str = Field(min_length=1, max_length=32767)
    name: str | None = Field(default=None, max_length=120)


class TranscribeBody(BaseModel):
    path: str = Field(min_length=1, max_length=32767)
    language: str = Field(default="auto", max_length=16)


class VoiceBody(BaseModel):
    mode: str | None = None
    profile_id: str | None = None
    reference_path: str | None = None
    reference_text: str | None = None
    builtin: str | None = None


class GenerateBody(BaseModel):
    engine: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=200_000)
    language: str = Field(default="hi", max_length=16)
    voice: VoiceBody = Field(default_factory=VoiceBody)
    params: dict[str, Any] = Field(default_factory=dict)


class ExportBody(BaseModel):
    path: str = Field(min_length=1, max_length=32767)


class LibraryBody(BaseModel):
    source_path: str = Field(min_length=1, max_length=32767)
    name: str = Field(min_length=1, max_length=120)
    language: str = Field(min_length=2, max_length=10)
    transcript: str = Field(min_length=1, max_length=4000)


class ExportSettings(BaseModel):
    export_dir: str | None = Field(default=None, max_length=32767)


class CancelBody(BaseModel):
    job_id: str | None = Field(default=None, max_length=150)


class ModelActionBody(BaseModel):
    engine: str = Field(min_length=1, max_length=64)


def register(app, *, publish, control_job, range_response):
    voice_studio.configure(publish)

    @app.get("/api/voice-studio/engines")
    def api_engines():
        return voice_studio.engines()

    @app.get("/api/voice-studio/state")
    def api_state():
        return voice_studio.state()

    @app.get("/api/voice-studio/settings")
    def api_settings():
        return voice_studio.settings()

    @app.put("/api/voice-studio/settings")
    def api_save_settings(body: ExportSettings):
        return voice_studio.save_settings(body.export_dir)

    @app.post("/api/voice-studio/reference")
    def api_reference(body: ReferenceBody):
        return voice_studio.import_reference(body.source_path, body.name)

    @app.post("/api/voice-studio/transcribe")
    def api_transcribe(body: TranscribeBody):
        return voice_studio.transcribe(body.path, body.language)

    @app.post("/api/voice-studio/generate")
    def api_generate(body: GenerateBody):
        return voice_studio.generate(body.model_dump())

    @app.post("/api/voice-studio/cancel")
    def api_cancel(body: CancelBody):
        result = control_job(voice_studio.SLUG, "cancel", body.job_id)
        publish({"type": "job.control", "slug": voice_studio.SLUG, "action": "cancel"})
        return {"ok": True, **result}

    @app.post("/api/voice-studio/models/{action}")
    def api_model_action(action: str, body: ModelActionBody):
        return voice_studio.model_action(body.engine, action)

    @app.get("/api/voice-studio/jobs")
    def api_jobs(limit: int = 50):
        jobs = [job for job in job_history.recent(limit=1000)
                if job.get("slug") == voice_studio.SLUG]
        return {"jobs": jobs[-max(1, min(limit, 200)):]}

    @app.get("/api/voice-studio/takes/{take_id}/audio")
    def api_take_audio(take_id: str, request: Request):
        path = voice_studio.take_audio(take_id)
        return range_response(path, request, "audio/wav")

    @app.post("/api/voice-studio/takes/{take_id}/export")
    def api_export(take_id: str, body: ExportBody):
        return voice_studio.export(take_id, body.path)

    @app.post("/api/voice-studio/library")
    def api_library(body: LibraryBody):
        return voice_studio.save_library(body.name, body.language,
                                         body.transcript, body.source_path)
