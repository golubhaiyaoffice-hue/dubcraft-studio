"""Native production migration regressions that do not require installed AI weights."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import unittest

from forge import job_control
from forge.prepare_api import app
from forge.tools import ai_visual, dubbing_exchange, tts, voice_assignments


class LocalProductionTests(unittest.TestCase):
    def test_core_adapters_resolve_from_this_repository(self):
        root = Path(__file__).resolve().parents[1]
        for module in (ai_visual, dubbing_exchange, tts, voice_assignments):
            self.assertTrue(Path(module.__file__).resolve().is_relative_to(root))
        routes = {(route.path, method) for route in app.routes for method in getattr(route, "methods", [])}
        for path, method in [
            ("/api/projects/{slug}/speakers/{action}", "POST"),
            ("/api/projects/{slug}/voice-assignments", "POST"),
            ("/api/projects/{slug}/analysis/visual/{block_id}/range", "PUT"),
            ("/api/projects/{slug}/script/exchange/save", "POST"),
            ("/api/projects/{slug}/tts/generate", "POST"),
            ("/api/projects/{slug}/takes/{lid}/audio", "GET"),
        ]:
            self.assertIn((path, method), routes)

    @unittest.skipUnless(os.name == "nt", "Windows can retain a handle to an exited process")
    def test_exited_owner_with_retained_process_handle_is_dead(self):
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"]) as child:
            identity = job_control.identity(child.pid)
            self.assertIsNotNone(identity)
            self.assertEqual(job_control.liveness(child.pid, identity), "alive")
            self.assertEqual(child.wait(timeout=6), 0)
            self.assertEqual(job_control.liveness(child.pid, identity), "dead")
