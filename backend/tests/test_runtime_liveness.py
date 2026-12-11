import os
import subprocess
import sys
import time
import unittest

from forge.fish_runtime import _pid_alive


class RuntimeLivenessTests(unittest.TestCase):
    def test_probe_leaves_owned_child_running_and_reports_exit(self):
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]) as child:
            try:
                self.assertTrue(_pid_alive(child.pid))
                self.assertIsNone(child.poll())
            finally:
                if child.poll() is None:
                    child.terminate()
                child.wait(timeout=10)
            self.assertFalse(_pid_alive(child.pid))

    @unittest.skipUnless(os.name == "nt", "the parent probe is a Windows call here")
    def test_worker_stops_when_the_service_that_started_it_dies(self):
        """The reported runaway: a worker kept computing after its service died."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        worker = (
            "import sys,time;"
            f"sys.path.insert(0,{root!r});"
            "from forge.worker.guard import install;"
            "install();"
            "time.sleep(120)"
        )
        service = (
            "import subprocess,sys,os;"
            "os.environ['DUBFORGE_SERVICE_PID']=str(os.getpid());"
            f"w=subprocess.Popen([sys.executable,'-c',{worker!r}],"
            "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);"
            "print(w.pid,flush=True);"
            "os._exit(0)"  # a crash: no cleanup at all
        )
        done = subprocess.run([sys.executable, "-c", service], capture_output=True, text=True, timeout=60)
        try:
            pid = int(done.stdout.strip())
        except ValueError:
            self.fail(f"helper did not report a worker pid: {done.stdout!r} {done.stderr!r}")
        for _ in range(80):  # the guard polls once a second
            if not _pid_alive(pid):
                return
            time.sleep(0.1)
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        self.fail(f"worker {pid} outlived the service that owned it")

