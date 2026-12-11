import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from forge import prepare_history as history
from forge.project import ProjectError


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = {"revision": 1, "asr_engine": "moss", "name": "Test"}
        self.state = {"stage": "segmented", "status": "idle", "progress": {}}
        patches = (
            patch.object(history, "require_project", return_value=self.root),
            patch.object(history, "load_project", side_effect=lambda _: self.project.copy()),
            patch.object(history, "save_project", side_effect=self.save_project),
            patch.object(history, "load_state", side_effect=lambda _: self.state.copy()),
            patch.object(history, "save_state", side_effect=lambda _, state: self.state.update(state)),
        )
        for active in patches:
            active.start()
            self.addCleanup(active.stop)

    def save_project(self, _slug, value, expected_revision):
        self.assertEqual(expected_revision, self.project["revision"])
        self.project = {**value, "revision": expected_revision + 1}
        return self.project

    def put(self, relative, content):
        file = self.root / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
        return file

    def test_delete_generate_undo_redo_retains_both_generations(self):
        audio = self.put("work/separation/vocals.wav", b"old audio")
        a = history.capture("test", "Original")
        audio.unlink()
        b = history.capture("test", "Delete")
        audio.write_bytes(b"new audio")
        c = history.capture("test", "Generate")
        history.checkout("test", b["version"], c["version"])
        self.assertFalse(audio.exists())
        history.checkout("test", a["version"], b["version"])
        self.assertEqual(audio.read_bytes(), b"old audio")
        history.checkout("test", c["version"], a["version"])
        self.assertEqual(audio.read_bytes(), b"new audio")
        self.assertEqual((history.folder(self.root) / "versions" / a["version"] / "work/separation/vocals.wav").read_bytes(), b"old audio")

    def test_correction_rollback_and_external_write_conflict(self):
        file = self.put("work/speakers/review/scene_001.json", b'{"text":"old"}')
        a = history.capture("test", "Old")
        file.write_bytes(b'{"text":"corrected"}')
        b = history.capture("test", "Correction")
        file.write_bytes(b"external change")
        with self.assertRaises(ProjectError):
            history.checkout("test", a["version"], b["version"])
        self.assertEqual(file.read_bytes(), b"external change")

    def test_saved_version_survives_more_than_forty_edits(self):
        transcript = self.put("work/asr/transcript.json", b"saved")
        saved = history.capture("test", "Saved project version")
        for revision in range(41):
            transcript.write_bytes(str(revision).encode())
            current = history.capture("test", "Correction")
        history.checkout("test", saved["version"], current["version"])
        self.assertEqual(transcript.read_bytes(), b"saved")

    def test_interrupted_checkout_recovers_previous_version(self):
        file = self.put("work/asr/transcript.json", b"old")
        a = history.capture("test", "Old")
        file.write_bytes(b"new")
        b = history.capture("test", "New")
        history.atomic_write_json(history.folder(self.root) / "pending-checkout.json", {"before": a["version"], "after": b["version"]})
        history.recover("test")
        self.assertEqual(file.read_bytes(), b"old")
        self.assertEqual(history.active(self.root), a["version"])

    def test_external_settings_and_invalid_manifest_do_not_overwrite_project(self):
        a = history.capture("test", "Old")
        self.project["asr_engine"] = "sensevoice"
        b = history.capture("test", "New settings")
        self.project["asr_engine"] = "external"
        with self.assertRaises(ProjectError):
            history.checkout("test", a["version"], b["version"])
        self.assertEqual(self.project["asr_engine"], "external")
        damaged = {**a, "settings": {"source": {"video_path": "wrong"}}}
        history.atomic_write_json(history.folder(self.root) / "versions" / a["version"] / "manifest.json", damaged)
        with self.assertRaises(ProjectError):
            history.version(self.root, a["version"])
        self.assertNotIn("source", self.project)
