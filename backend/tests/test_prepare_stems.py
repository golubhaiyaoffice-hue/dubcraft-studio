import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from forge import prepare_api
from forge.atomicio import replace_asset
from forge.project import ProjectError
from forge.tools import separation


class PrepareStemTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project = {"dubbing_workflow": "multi", "background": "keep"}
        guard = patch.object(prepare_api.prepare_history, "capture")
        guard.start()
        self.addCleanup(guard.stop)
        self.put("work/separation/vocals.wav", b"vocals")
        self.put("work/separation/background.wav", b"background")
        self.put("work/audio/source_48k.wav", b"original")

    def put(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def remove(self, role):
        with patch.object(prepare_api, "require_project", return_value=self.root), \
                patch.object(prepare_api, "load_project", return_value=self.project), \
                patch.object(prepare_api, "idle"):
            return prepare_api.remove_stem("test", role)

    def test_vocal_removal_keeps_background_and_original(self):
        archive = self.remove("vocals")["archive"]
        self.assertEqual((archive / "work/separation/vocals.wav").read_bytes(), b"vocals")
        self.assertFalse((self.root / "work/separation/vocals.wav").exists())
        self.assertEqual((self.root / "work/separation/background.wav").read_bytes(), b"background")
        self.assertEqual((self.root / "work/audio/source_48k.wav").read_bytes(), b"original")

    def test_vocal_transcript_blocks_vocals_and_allows_background_removal(self):
        self.put("work/asr/transcript.json", b"{}")
        self.put("work/asr/input.json", json.dumps({"audio_source": "vocals"}).encode())
        with self.assertRaisesRegex(ProjectError, "current transcript"):
            self.remove("vocals")
        self.remove("background")
        self.assertEqual((self.root / "work/separation/vocals.wav").read_bytes(), b"vocals")

    def test_background_delivery_blocks_background_without_blocking_unused_vocals(self):
        self.put(prepare_api.workflow.SCRIPT, b'{"lines": [{"target_text": "Translated"}]}')
        with self.assertRaisesRegex(ProjectError, "keeps the background"):
            self.remove("background")
        self.remove("vocals")
        self.assertEqual((self.root / "work/separation/background.wav").read_bytes(), b"background")

    def test_original_audio_can_still_depend_on_vocals_for_window_planning(self):
        key = "a" * 64
        rel = f"work/asr/windows/{key}/plan.json"
        self.put("work/asr/input.json", b'{"audio_source": "original", "processing": "windows"}')
        self.put("work/asr/transcript.json", json.dumps({"window_plan": str(self.root / rel)}).encode())
        self.put(rel, json.dumps({"activity_source": str(self.root / "work/separation/vocals.wav")}).encode())
        with self.assertRaisesRegex(ProjectError, "processing windows"):
            self.remove("vocals")
        self.remove("background")

    def test_original_transcript_does_not_block_separation(self):
        self.put("work/asr/input.json", b'{"audio_source": "original"}')
        self.put("work/asr/transcript.json", b'{"segments": [{"id": 1}]}')
        with patch.object(prepare_api, "require_project", return_value=self.root), \
                patch.object(prepare_api, "load_project", return_value=self.project), \
                patch.object(prepare_api, "prepare_job") as launch:
            prepare_api.start_separation("test", prepare_api.Separate(target="both"))
        self.assertEqual(launch.call_args.kwargs["target"], "both")
        self.assertEqual((self.root / "work/asr/transcript.json").read_bytes(), b'{"segments": [{"id": 1}]}')

    def test_regenerating_background_keeps_the_vocals_dependency(self):
        self.put("work/asr/transcript.json", b"{}")
        self.put("work/asr/input.json", b'{"audio_source": "vocals"}')
        with patch.object(prepare_api, "require_project", return_value=self.root), \
                patch.object(prepare_api, "load_project", return_value=self.project), \
                patch.object(prepare_api, "prepare_job") as launch:
            with self.assertRaisesRegex(ProjectError, "current transcript"):
                prepare_api.start_separation("test", prepare_api.Separate(target="both"))
            launch.assert_not_called()
            prepare_api.start_separation("test", prepare_api.Separate(target="background"))
            self.assertEqual(launch.call_args.kwargs["target"], "background")

    def test_failed_retranscription_restores_review_and_raw_transcript(self):
        raw = self.put("work/asr/transcript.json", b'{"segments": [{"id": 1}]}')
        review = self.put(f"{prepare_api.workflow.REVIEW}/scene_001.json", b'{"lines": [{"line_id": "L000001"}]}')
        expected = raw.read_bytes(), review.read_bytes()

        def fail_after_writing(_slug, *, force):
            self.assertTrue(force)
            self.put("work/asr/transcript.json", b"partial replacement")
            raise ProjectError("ASR_FAILED", "Engine failed.")

        with patch.object(prepare_api, "require_project", return_value=self.root), \
                patch.object(prepare_api.segment, "transcribe_review", side_effect=fail_after_writing):
            with self.assertRaisesRegex(ProjectError, "Engine failed"):
                prepare_api.rerun_transcription("test")
        self.assertEqual((raw.read_bytes(), review.read_bytes()), expected)

    def test_cancelled_retranscription_restores_settings_and_previous_transcript(self):
        raw = self.put("work/asr/transcript.json", b'{"segments": [{"id": 1}]}')
        project = {"revision": 4, "dubbing_workflow": "single", "asr_engine": "sensevoice",
                   "asr_audio_source": "original", "languages": {"source": "en"}}
        current = project.copy()

        def persist(_slug, changed, *, expected_revision):
            self.assertEqual(expected_revision, current["revision"])
            current.update(changed, revision=expected_revision + 1)
            for key in set(current) - set(changed) - {"revision"}:
                del current[key]
            return current.copy()

        def cancel(_slug, *, force):
            self.assertTrue(force)
            self.assertEqual(current["asr_language"], "zh")
            self.assertEqual(current["asr_engine"], "moss")
            self.put("work/asr/transcript.json", b"candidate")
            raise ProjectError("CANCELLED", "Cancelled by user.")

        with patch.object(prepare_api, "require_project", return_value=self.root), \
                patch.object(prepare_api, "load_project", side_effect=lambda _slug: current.copy()), \
                patch.object(prepare_api, "save_project", side_effect=persist), \
                patch.object(prepare_api.asr_engines, "compatible"), \
                patch.object(prepare_api.segment, "transcribe_review", side_effect=cancel):
            with self.assertRaisesRegex(ProjectError, "Cancelled"):
                prepare_api.rerun_transcription("test", prepare_api.Retranscription(
                    expected_revision=4, dubbing_workflow="multi", asr_language="zh", asr_audio_source="vocals"))

        self.assertEqual(raw.read_bytes(), b'{"segments": [{"id": 1}]}')
        self.assertEqual({key: value for key, value in current.items() if key != "revision"},
                         {key: value for key, value in project.items() if key != "revision"})


class SeparationDiscoveryTests(unittest.TestCase):
    def discover(self, stdout, stderr="", returncode=0):
        runner, py, uvr = Path(separation.__file__), Path(sys.executable), Path(__file__).parent
        completed = subprocess.CompletedProcess([], returncode, stdout, stderr)
        with patch.object(separation, "_runner_cfg", return_value=(runner, py, uvr)), \
                patch.object(separation.subprocess, "run", return_value=completed):
            return separation.discover_models()

    def test_empty_worker_stdout_reports_real_error(self):
        result = self.discover("", "Traceback\nImportError: worker startup failed\n", 1)
        self.assertFalse(result["ok"])
        self.assertIn("ImportError: worker startup failed", result["error"])

    def test_bad_descriptor_does_not_hide_compatible_models(self):
        result = self.discover(json.dumps({"ok": True, "models": [
            {"filename": "bad.ckpt", "instruments": 3},
            {"filename": "vocals.onnx", "primary_stem": "Vocals"},
            {"filename": "instrumental.ckpt", "instruments": ["Vocals", "Instrumental"]},
        ]}))
        self.assertTrue(result["ok"])
        self.assertEqual([(m["vocal"], m["instrumental"]) for m in result["models"]],
                         [(True, False), (True, True)])
        self.assertEqual(result["skipped"][0]["filename"], "bad.ckpt")

    def test_prepare_workers_start_by_file_path(self):
        workers = Path(separation.__file__).resolve().parents[1] / "worker"
        for script in ("separation_runner.py", "moss_runner.py", "whisperx_align.py"):
            with self.subTest(script=script):
                result = subprocess.run([sys.executable, str(workers / script), "--help"],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_stem_publish_retries_sharing_violation_without_removing_old_stem(self):
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder) / "staged.wav"
            final = Path(folder) / "background.wav"
            staged.write_bytes(b"new")
            final.write_bytes(b"old")
            replace = Path.replace

            def busy_then_replace(source, dest):
                self.assertEqual(dest.read_bytes(), b"old")
                if mocked.call_count == 1:
                    raise PermissionError("Temporary sharing violation")
                return replace(source, dest)

            with patch.object(separation, "replace_asset", side_effect=busy_then_replace) as mocked, \
                    patch.object(separation.time, "sleep"):
                separation._publish_stem(staged, final)
            self.assertEqual(final.read_bytes(), b"new")

    @unittest.skipUnless(os.name == "nt", "Windows review reader sharing")
    def test_publish_stem_with_an_open_windows_review_reader(self):
        import ctypes
        import msvcrt
        from ctypes import wintypes as win

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID, win.DWORD, win.DWORD, win.HANDLE]
        kernel.CreateFileW.restype = win.HANDLE
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder) / "staged.wav"
            final = Path(folder) / "background.wav"
            staged.write_bytes(b"new")
            final.write_bytes(b"old")
            handle = kernel.CreateFileW(str(final), 0x80000000, 7, None, 3, 0, None)
            self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
            with os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY), "rb") as reader:
                replace_asset(staged, final)
                self.assertEqual(reader.read(), b"old")
                self.assertEqual(final.read_bytes(), b"new")
