"""Honest capability declarations for this build.

Every feature that this milestone does *not* implement is declared here and
answered with a machine-readable refusal, so the UI can never show a control that
silently 404s or, worse, appears to succeed. Nothing in this module performs work.

Scope note (owner decision D-01): FilmCraft owns editing, retiming and render
composition. Advanced timing/fit, mixing and dubbing-specific delivery are the
later Edit milestone and are therefore *deferred*, not broken.
"""
from __future__ import annotations

from .project import ProjectError


class DeferredError(ProjectError):
    """A recognised capability request for a feature this milestone defers.

    Serialised like every other ProjectError but with HTTP 501 so a client can
    tell "not implemented in this build" apart from "you asked wrongly".
    """

    http_status = 501

    def __init__(self, key: str):
        spec = DEFERRED.get(key) or {}
        super().__init__(
            "CAPABILITY_DEFERRED",
            spec.get("reason") or f"{key} is not implemented in this build.",
            "Use FilmCraft's Edit workspace for this step, or wait for the Edit milestone.",
            retryable=False,
        )
        self.key = key
        self.milestone = spec.get("milestone", "Edit")
        self.label = spec.get("label", key)

    def as_dict(self) -> dict:
        return {
            **super().as_dict(),
            "capability": self.key,
            "milestone": self.milestone,
            "deferred": True,
        }


DEFERRED: dict[str, dict] = {
    "fit.validate": {
        "label": "Timing & Fit analysis",
        "milestone": "Edit",
        "reason": "Per-dialogue duration fitting is part of the Edit milestone; this build does not compute fit decisions.",
        "planned": [
            "classify every dialogue against its source slot",
            "maximum-fit preview with audio/video retiming",
            "explicit overrun waivers recorded in the delivery report",
        ],
    },
    "fit.apply": {
        "label": "Fitted audio generation",
        "milestone": "Edit",
        "reason": "Fitted (time-companded) dialogue audio is produced in the Edit milestone; generated takes stay at natural duration here.",
        "planned": ["time-compand a take into its slot", "keep the unfitted take immutable"],
    },
    "mix.render": {
        "label": "Dubbing mix and final render",
        "milestone": "Edit",
        "reason": "FilmCraft renders the sequence; a dubbing-specific mix policy is part of the Edit milestone.",
        "planned": ["dialogue/bed gain policy", "ducking", "loudness target"],
    },
    "export.srt": {
        "label": "SRT export",
        "milestone": "Edit",
        "reason": "Subtitle export is not wired in this build.",
        "planned": ["SRT from published dialogue timing"],
    },
    "export.premiere": {
        "label": "Premiere XML export",
        "milestone": "Edit",
        "reason": "FilmCraft writes FCP7 XML/interchange itself; a second Premiere writer is deliberately not ported (owner decision D-01).",
        "planned": [],
    },
    "edit.sequence": {
        "label": "Python timeline editor",
        "milestone": "never",
        "reason": "FilmCraft owns the timeline, playback and sequence model; DubForge does not reimplement them.",
        "planned": [],
    },
    "qc.verify": {
        "label": "Delivery QC",
        "milestone": "Edit",
        "reason": "QC inspects a rendered deliverable, which the Edit milestone produces.",
        "planned": ["stream/duration/loudness verification of the delivered file"],
    },
    "diarization.cross_engine": {
        "label": "Diarization on any ASR engine",
        "milestone": "later",
        "reason": "Only the installed diarizing engine provides speaker turns; other engines are single-speaker.",
        "planned": [],
    },
    "translation.auto": {
        "label": "Automatic translation",
        "milestone": "never",
        "reason": "Script translation is an explicit exchange step (export prompt, paste result); no model is invoked implicitly.",
        "planned": [],
    },
    "dialogue.exclude": {
        "label": "Exclude a dialogue from delivery",
        "milestone": "Edit",
        "reason": "Line exclusion changes what the mix and sequence contain, which the Edit milestone owns; hiding a line here would silently disagree with FilmCraft's render.",
        "planned": ["exclude a line from the delivered mix", "record the exclusion in the delivery report"],
    },
    "voices.verify": {
        "label": "Reference re-transcription check",
        "milestone": "later",
        "reason": "This build validates a reference's audio and transcript when it is saved, but does not re-transcribe it to compare; that needs the diarizing ASR model resident.",
        "planned": ["re-transcribe a saved reference", "compare against the stored transcript and flag drift"],
    },
    "project.rename": {
        "label": "Rename a project",
        "milestone": "later",
        "reason": "The project folder name is the project identity used by takes, history and the open sequence; renaming needs a coordinated migration.",
        "planned": ["rename with a migration record", "refuse while any job or open session references the project"],
    },
    "project.archive": {
        "label": "Archive a project",
        "milestone": "later",
        "reason": "Archiving moves a project out of the active list; the retention policy and restore path are not decided yet.",
        "planned": ["move to an archive folder", "restore an archived project"],
    },
}


def describe(key: str) -> dict:
    spec = DEFERRED.get(key)
    if not spec:
        return {"capability": key, "deferred": False}
    return {"capability": key, "deferred": True, **spec}


def manifest() -> dict:
    """Machine-readable map for clients: what exists, what is deferred."""
    return {
        "implemented": [
            "prepare.media", "prepare.separation", "prepare.transcription",
            "prepare.transcript_edit", "prepare.history",
            "casting.speakers", "casting.voice_assignment",
            "analysis.visual", "analysis.custom_prompt", "analysis.review",
            "analysis.explain", "analysis.narration_import",
            "script.exchange", "script.line_edit", "script.revisions",
            "tts.generate", "tts.regenerate", "tts.take_history", "tts.approve", "tts.control",
            "jobs.list", "jobs.control", "jobs.history", "events.sse",
            "voices.crud", "voices.reference",
            "models.registry", "models.runtime", "models.parameters", "models.recommend",
            "system.hardware", "system.profiles", "system.setup",
        ],
        "deferred": {key: describe(key) for key in DEFERRED},
    }
