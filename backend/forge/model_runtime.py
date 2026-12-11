"""Retained VoxCPM2 worker and machine-global single-GPU ownership protocol.

Both DubForge servers (production and QA) share one GPU and one ownership file.
Ownership of the retained worker is verified by creation-time tokens, so Windows
PID reuse can never impersonate an owner. The owning server heartbeats the file
every few seconds; a verified-dead owner is reclaimed automatically, while an
orphan (worker alive, owning server dead) is surfaced as MODEL_ORPHANED and is
releasable only through the explicit `recover_stale()` admin action.

States exposed by snapshot(): none | live | orphan | unresponsive | stale | unverified.
This module never kills unrelated GPU processes, never reclaims from a genuinely
alive active worker, and never bypasses VRAM safety guards.
"""

from __future__ import annotations

import os
import json
import time
import threading
import subprocess
import queue
import tempfile
import ctypes
from pathlib import Path
from contextlib import contextmanager

from . import models, job_control
from .project import ProjectError
from .atomicio import read_json, atomic_write_json
from .manifest import iso_now

LOCK = threading.Lock()
proc = None
events = None
busy = False
pending_unload = False
status = 'unloaded'
error = None
last_used = None
# Set by abort() while a user cancel is in flight, so run() reports CANCELLED
# instead of a worker crash.
cancelled = False
# 0 keeps models loaded until Unload; 1 is "immediately after a job".
RETENTION_CHOICES = (0, 1, 60, 180, 300, 600, 1800)
retention = 300

OWNER = Path(tempfile.gettempdir()) / 'DubForge-model-runtime.json'
WEDGE_TTL_S = 45  # heartbeat older than this while both processes live => unresponsive
_session = None


def _session_id() -> str:
    global _session
    if _session is None:
        import uuid
        _session = uuid.uuid4().hex
    return _session


def _owner_payload(now: float | None = None) -> dict:
    now = time.time() if now is None else now
    return {
        'schema': 2,
        'pid': os.getpid(),
        'token': job_control.identity(os.getpid()),
        'server_pid': os.getpid(),
        'server_token': job_control.identity(os.getpid()),
        'session': _session_id(),
        'created_at': iso_now(),
        'heartbeat_at': now,
    }


def _owner_read():
    """None => missing; 'corrupt' => unreadable file; dict => record."""
    try:
        info = read_json(OWNER, default=None)
    except Exception:
        return 'corrupt'
    if info is None:
        return None
    if not isinstance(info, dict) or not info.get('pid'):
        return 'corrupt'
    return info


def _owner_state(info):
    """(state, detail) — see module docstring. Never raises."""
    if info == 'corrupt':
        return 'unverified', {'reason': 'ownership record is corrupt or malformed'}
    if not info:
        return 'none', None
    worker = job_control.liveness(info.get('pid'), info.get('token'))
    server = (job_control.liveness(info.get('server_pid'), info.get('server_token'))
              if info.get('server_pid') else 'unverified')
    detail = {'worker_state': worker, 'server_state': server,
              'owner_pid': info.get('pid'), 'server_pid': info.get('server_pid'),
              'owner_session': info.get('session')}
    if worker == 'unverified' or server == 'unverified':
        return 'unverified', detail
    if worker == 'alive' and server == 'alive':
        hb = info.get('heartbeat_at')
        try:
            hb = float(hb)
        except (TypeError, ValueError):
            hb = 0.0
        age = time.time() - hb if hb else 10 ** 9
        detail['heartbeat_age_s'] = round(age, 1)
        if age > WEDGE_TTL_S:
            return 'unresponsive', detail
        return 'live', detail
    if worker == 'alive' and server == 'dead':
        return 'orphan', detail
    return 'stale', detail


def _owner_block(info):
    state, detail = _owner_state(info)
    out = {'file': str(OWNER), 'state': state, **(detail or {})}
    out.pop('server_state', None)
    out.pop('worker_state', None)
    out['worker_state'] = (detail or {}).get('worker_state')
    out['server_state'] = (detail or {}).get('server_state')
    return out


def _preference_path():
    from .paths import projects_root
    return projects_root() / '.runtime/model-preferences.json'


def _saved_retention(default=300):
    try:
        value = int((read_json(_preference_path(), {}) or {}).get('retention_seconds', default))
    except (TypeError, ValueError):
        value = default
    return value if value in RETENTION_CHOICES else default


def load_retention():
    """Apply the saved preference to this process; the sweeps read it live."""
    global retention
    retention = _saved_retention()
    return retention


def snapshot():
    global status
    load_retention()
    if proc and proc.poll() is not None:
        status = 'error'
    rows = []
    registry = {m['id']: m for m in models.probe_all()}
    from .tools import tts_engines
    owner_info = _owner_read()
    owner = _owner_block(owner_info)
    gpu = models.gpu_info()
    total_mb = None
    try:
        total_mb = gpu.get('memory_total_mb') if isinstance(gpu, dict) else None
    except Exception:
        pass
    my_server_pid = os.getpid()
    for eid, engine in tts_engines.ENGINES.items():
        av = tts_engines.availability(eid)
        row = {'id': eid, 'name': engine.get('display', eid), 'purpose': 'Speech synthesis',
               'available': av['available'],
               'selectable': av['available'],
               'installed': av.get('installed'),
               'resident': av.get('resident'),
               'vram_ok': av.get('vram_ok'),
               'warning': av.get('warning'),
               'availability_note': av.get('note') or av.get('reason'),
               'status': av.get('status', 'unknown'),
               'next_action': av.get('next_action'),
               'state': (('owned by another server' if owner['state'] in ('live', 'unresponsive')
                          else 'orphaned — previous session interrupted' if owner['state'] == 'orphan'
                          else status)
                         if eid == 'voxcpm2' and owner.get('server_pid') != my_server_pid
                         else (status if eid == 'voxcpm2' else ('batch-managed' if eid != 'fish_drama3'
                                                                else _fish_state()))),
               'manual_supported': eid in ('voxcpm2', 'fish_drama3'),
               'active_jobs': int(busy) if eid == 'voxcpm2' else None,
               'last_used': last_used if eid == 'voxcpm2' else None,
               'location': str(models.paths_cfg().get('voxcpm_model')) if eid == 'voxcpm2' else None,
               'error': error if eid == 'voxcpm2' else av.get('load_error'),
               'vram_free_mb': av.get('vram_free_mb'), 'vram_required_mb': av.get('vram_required_mb'),
               'vram_total_mb': total_mb,
               'installed': av.get('installed'), 'runtime_exists': av.get('runtime_exists'),
               'capability': av.get('capability'),
               'owner': owner if eid == 'voxcpm2' else None}
        if eid == 'voxcpm2':
            row['retention_supported'] = True
        rows.append(row)
        configured = registry.get(eid, {})
        rows[-1].update(installed=rows[-1]['installed'] if rows[-1]['installed'] is not None else configured.get('path_exists', False),
                        location=configured.get('path') or rows[-1]['location'])
    for eid, m in registry.items():
        if eid not in tts_engines.ENGINES:
            rows.append({'id': eid, 'name': m.get('display', eid), 'purpose': m.get('engine', 'Local model'),
                         'available': m.get('available', False), 'installed': m.get('path_exists', False),
                         'location': m.get('path'), 'state': 'adapter-managed / not measured',
                         'manual_supported': False, 'active_jobs': None,
                         'capability': {'retention': False, 'manual_lifecycle': False}})
    from .tools.ai_visual import installed_vision
    lfm, projector, executable = installed_vision()
    installed = lfm.is_file() and projector.is_file()
    rows.append({'id': 'lfm3_omni', 'name': 'LFM3 Omni 2B Q8_0', 'purpose': 'AI Visual analysis',
                 'installed': installed, 'available': bool(installed and executable),
                 'location': str(lfm), 'state': 'job-managed / not measured',
                 'manual_supported': False, 'active_jobs': None,
                 'capability': {'retention': False, 'manual_lifecycle': False}})
    from . import fish_runtime
    from .paths import package_cfg, package_root
    pkg = package_cfg()
    package = {
        'name': pkg.get('name'),
        'version': pkg.get('version'),
        'profile': pkg.get('profile'),
        'vram_budget_mb': pkg.get('vram_budget_mb'),
        'root': str(package_root()),
        'gpu': gpu.get('name') if isinstance(gpu, dict) else None,
        'gpu_vram_mb': gpu.get('memory_total_mb') if isinstance(gpu, dict) else None,
        'driver': gpu.get('driver') if isinstance(gpu, dict) else None,
    } if pkg else None
    return {'models': rows, 'retention_seconds': retention,
            'fish': fish_runtime.status(),
            'gpu': gpu,
            'package': package,
            'memory_scope': 'GPU totals, not per-model allocation',
            'cpu_memory_bytes': None,
            'ownership': owner}


def _fish_state() -> str:
    from . import fish_runtime
    st = fish_runtime.status()
    return st['state']


def start():
    if os.name == 'nt':
        import ctypes as _c
        k = _c.WinDLL('kernel32')
        k.CreateMutexW.restype = _c.c_void_p
        k.WaitForSingleObject.argtypes = [_c.c_void_p, _c.c_ulong]
        k.ReleaseMutex.argtypes = [_c.c_void_p]
        k.CloseHandle.argtypes = [_c.c_void_p]
        h = k.CreateMutexW(None, False, 'Local\\DubForgeRetainedVox')
        result = k.WaitForSingleObject(h, 1000)
        if result not in (0, 128):
            k.CloseHandle(h)
            raise ProjectError('MODEL_OWNED_ELSEWHERE',
                               'Another DubForge server is claiming the retained VoxCPM2 runtime right now.',
                               'Retry in a moment.', retryable=True)
        try:
            return _start()
        finally:
            k.ReleaseMutex(h)
            k.CloseHandle(h)
    return _start()


def _start():
    global proc, events, status
    if proc and proc.poll() is None:
        return
    info = _owner_read()
    state, detail = _owner_state(info)
    if state == 'live':
        raise ProjectError('MODEL_OWNED_ELSEWHERE',
                           f"VoxCPM2 is held by another live DubForge server (worker pid {info.get('pid')}, "
                           f"server pid {info.get('server_pid')}); unload it there first or wait for that job to finish.",
                           'Retry after the owning job finishes, or release the model in the Model Manager on the owning server.',
                           retryable=True)
    if state == 'orphan':
        raise ProjectError('MODEL_ORPHANED',
                           'The previous server stopped unexpectedly; an interrupted VoxCPM2 worker from that session is still alive. '
                           'It should exit after finishing its current line.',
                           'Wait ~1 minute and retry, or use POST /api/models/runtime/voxcpm2/recover for explicit recovery.',
                           retryable=True)
    if state == 'unresponsive':
        raise ProjectError('MODEL_OWNER_UNRESPONSIVE',
                           f"VoxCPM2's owner is alive but stopped reporting (heartbeat {detail.get('heartbeat_age_s')}s old); it may be wedged.",
                           'Wait a little and check for an active job; if it persists, use explicit recovery after verification.',
                           retryable=True)
    if state == 'unverified':
        raise ProjectError('MODEL_OWNERSHIP_UNVERIFIED',
                           'VoxCPM2 ownership exists but its liveness cannot be verified; refusing to touch the model.',
                           'Check whether the recorded owner process is genuinely running, then retry or use explicit recovery.',
                           retryable=True)
    # 'none' or 'stale': verified-dead or absent owner — reclaim the record.
    if OWNER.exists():
        OWNER.unlink()
    try:
        with OWNER.open('x') as f:
            json.dump(_owner_payload(), f)
    except FileExistsError:
        raise ProjectError('MODEL_OWNED_ELSEWHERE', 'Another backend claimed the model', 'Retry.', retryable=True)
    status = 'loading'
    cfg = models.paths_cfg()
    python = str(cfg['voxcpm_python'])
    env = dict(os.environ)
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1]) + os.pathsep + env.get('PYTHONPATH', '')
    env['PYTHONIOENCODING'] = 'utf-8'
    proc = subprocess.Popen([python, '-m', 'forge.worker.gpu_worker', '--daemon'],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding='utf-8', errors='replace', env=env, bufsize=1)
    job_control.join_service_job(proc.pid)
    atomic_write_json(OWNER, {**_owner_payload(), 'pid': proc.pid,
                              'token': job_control.identity(proc.pid)})
    events = queue.Queue()
    p = proc
    q = events

    def drain():
        for line in p.stdout:
            try:
                q.put(json.loads(line))
            except ValueError:
                pass
        q.put({'event': 'command_done', 'rc': 3, 'error': 'Worker exited'})

    threading.Thread(target=drain, daemon=True).start()

    def drain_errors():
        for _ in p.stderr:
            pass

    threading.Thread(target=drain_errors, daemon=True).start()


def run(job, on_event=lambda e: None, timeout=1800):
    global busy, status, error, last_used, cancelled
    if not LOCK.acquire(False):
        raise ProjectError('MODEL_BUSY', 'Model is loading or generating; wait before another request.',
                           'Retry when the current command finishes.', retryable=True)
    if busy:
        LOCK.release()
        raise ProjectError('MODEL_BUSY', 'Previous timed-out command is still finishing safely.',
                           'Retry when it completes.', retryable=True)
    busy = True
    cancelled = False
    retiring = False
    try:
        start()
        proc.stdin.write(json.dumps(job, ensure_ascii=False) + '\n')
        proc.stdin.flush()
        on_event({'event': 'worker_started', 'worker_pid': proc.pid,
                  'worker_module': 'forge.worker.gpu_worker',
                  'worker_python': models.paths_cfg()['voxcpm_python']})
        deadline = time.monotonic() + timeout
        while True:
            try:
                e = events.get(timeout=max(.1, deadline - time.monotonic()))
            except queue.Empty:
                retiring = True
                owned = proc
                owned.stdin.close()

                def await_retirement():
                    global busy, last_used
                    owned.wait()
                    busy = False
                    last_used = time.time()
                threading.Thread(target=await_retirement, daemon=True).start()
                raise ProjectError('MODEL_TIMEOUT',
                                   'Worker is finishing its timed-out command and will exit safely. No unrelated process was stopped.',
                                   'Retry after it exits.', retryable=True)
            if e.get('event') == 'command_done':
                if e.get('rc'):
                    if cancelled:
                        raise ProjectError('CANCELLED', 'Generation cancelled; the retained worker was stopped.',
                                           'Generate again when you are ready.', retryable=True)
                    raise ProjectError('MODEL_EXECUTION_FAILED', e.get('error') or 'Worker failed; inspect generation events',
                                       'Inspect the worker log; retry once.', retryable=True)
                status = 'loaded'
                error = None
                return 0
            on_event(e)
    except Exception as exc:
        if not cancelled:
            status = 'error'
            error = str(exc)
        raise
    finally:
        if not retiring:
            busy = False
            last_used = time.time()
        LOCK.release()


def load():
    """Explicit Load. A VRAM estimate is advisory only — the load is attempted.

    The retained VoxCPM2 worker performs the real allocation; if it cannot, the
    runtime's actual error (e.g. CUDA out of memory) is reported to the caller.
    Only a physically empty GPU (< 256 MiB free) is refused up front, because
    there is nothing to attempt.
    """
    free = models.nvidia_smi_free_mb()
    alive = bool(proc and proc.poll() is None)
    if not alive and free is not None and free < 256:
        raise ProjectError('GPU_INSUFFICIENT',
                           f'Only {free} MiB of VRAM is free; there is no memory to load the model into.',
                           'Free GPU memory (close other GPU applications) and retry.',
                           retryable=True)
    return run({'cmd': 'load', 'model_dir': models.paths_cfg()['voxcpm_model'], 'device': 'cuda'})


def unload():
    global proc, status, pending_unload
    if not LOCK.acquire(False):
        raise ProjectError('MODEL_BUSY', 'Cannot unload a model used by an active command; retry after completion.',
                           'Retry after the command finishes.', retryable=True)
    try:
        if busy:
            raise ProjectError('MODEL_BUSY', 'Timed-out inference is still finishing safely.',
                               'Retry after it exits.', retryable=True)
        if proc and proc.poll() is None:
            status = 'unloading'
            proc.stdin.close()
            proc.wait(timeout=30)
        proc = None
        status = 'unloaded'
        pending_unload = False
        old = read_json(OWNER, {}) or {}
        if old.get('server_pid') == os.getpid():
            OWNER.unlink(missing_ok=True)
    finally:
        LOCK.release()


def abort():
    """Stop the app-owned retained worker mid-inference (explicit user cancel).

    Only the worker this server started is touched; nothing else on the GPU is
    signalled. The run() caller sees a CANCELLED error, the model is reported as
    unloaded, and the next request loads a fresh worker.
    """
    global proc, status, error, busy, pending_unload, cancelled
    victim = proc
    if not victim or victim.poll() is not None:
        proc = None
        status = 'unloaded'
        error = None
        busy = False
        pending_unload = False
        return {'aborted': False, 'detail': 'no running worker'}
    cancelled = True
    try:
        victim.terminate()
        victim.wait(timeout=15)
    except subprocess.TimeoutExpired:
        victim.kill()
        victim.wait(timeout=15)
    except OSError:
        pass
    try:
        if victim.stdin and not victim.stdin.closed:
            victim.stdin.close()
    except OSError:
        pass
    proc = None
    status = 'unloaded'
    error = None
    busy = False
    pending_unload = False
    old = read_json(OWNER, {}) or {}
    if old.get('server_pid') == os.getpid():
        OWNER.unlink(missing_ok=True)
    return {'aborted': True, 'pid': victim.pid}


def owned_tts():
    """Existing local subprocess handles are the ownership proof for release."""
    from . import fish_runtime
    rows = {}
    worker, fish = proc, fish_runtime._proc
    if worker is not None and worker.poll() is None:
        rows["voxcpm2"] = {"pid": worker.pid, "status": status, "busy": busy}
    if fish_runtime._owned_local and fish is not None and fish.poll() is None:
        rows["fish_drama3"] = {"pid": fish.pid, "status": fish_runtime._state,
                             "busy": fish_runtime.active_inferences() > 0}
    return rows


TTS_BATCH = threading.RLock()


@contextmanager
def generation_runtime(engine):
    """Release an incompatible idle local runtime before a new heavy batch."""
    from . import fish_runtime
    from .tools.tts_engines import ENGINES
    if not TTS_BATCH.acquire(blocking=False):
        raise ProjectError("MODEL_BUSY", "Another speech generation batch is using the models.", retryable=True)
    try:
        if ENGINES.get(engine, {}).get("vram_mb", 0) > 0:
            for name in owned_tts():
                if name != engine:
                    (unload if name == "voxcpm2" else fish_runtime.unload)()
        yield
    finally:
        TTS_BATCH.release()

def configure(seconds):
    global retention
    if seconds not in RETENTION_CHOICES:
        raise ProjectError('RETENTION_INVALID', 'Use 0 (keep),1 (immediate),60,180,300,600 or1800 seconds',
                           'Pick one of the supported retention values.', retryable=False)
    retention = seconds
    # Project-root-scoped preference; no project settings are changed. Applies to
    # both the VoxCPM2 retained worker and the retained Fish server.
    atomic_write_json(_preference_path(), {'retention_seconds': seconds})


def idle_due(now=None):
    return bool(proc and not busy and last_used and ((retention and (now or time.time()) - last_used >= retention) or pending_unload))


def _touch_owner_heartbeat():
    try:
        info = read_json(OWNER, default=None)
        if info and info.get('server_pid') == os.getpid() and proc and proc.poll() is None:
            info['heartbeat_at'] = time.time()
            atomic_write_json(OWNER, info)
    except Exception:
        pass


def recover_stale():
    """Explicit, verified release of a retained worker record (admin action).

    Refuses to touch a live owner. Kills only a verified DubForge orphan
    (creation-time token match => it is our retained worker), never an
    unrelated process. Returns a structured report.
    """
    info = _owner_read()
    if info == 'corrupt':
        raise ProjectError('MODEL_OWNERSHIP_UNVERIFIED',
                           'Ownership record is corrupt; refusing to delete it automatically (a live owner may depend on it).',
                           'Inspect processes, then restart both servers if the owner is confirmed gone, or remove the stale file manually.',
                           retryable=False)
    if not info:
        return {'recovered': False, 'action': 'no-record', 'detail': 'no ownership record present'}
    worker = job_control.liveness(info.get('pid'), info.get('token'))
    server = job_control.liveness(info.get('server_pid'), info.get('server_token')) if info.get('server_pid') else 'unverified'
    pid = int(info.get('pid', 0) or 0)
    if worker == 'alive' and server == 'dead':
        if job_control.identity(pid) != info.get('token'):
            raise ProjectError('MODEL_OWNERSHIP_UNVERIFIED',
                               'Orphan identity changed during recovery; refusing to terminate anything.',
                               'Retry the recovery.', retryable=True)
        if os.name == 'nt':
            k = ctypes.WinDLL('kernel32', use_last_error=True)
            k.OpenProcess.restype = ctypes.c_void_p
            h = k.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
            if not h:
                raise ProjectError('MODEL_ORPHAN_KILL_FAILED',
                                   f'Cannot open the orphaned worker (pid {pid}) for termination (access denied or it exited).',
                                   'Check permissions; if it already exited, run recovery again.', retryable=True)
            if not k.TerminateProcess(h, 0):
                err = k.GetLastError()
                k.CloseHandle(h)
                raise ProjectError('MODEL_ORPHAN_KILL_FAILED',
                                   f'TerminateProcess failed for pid {pid} (Windows error {err}).',
                                   'Check permissions or terminate the process manually.', retryable=True)
            k.CloseHandle(h)
        else:
            os.kill(pid, 15)
        OWNER.unlink(missing_ok=True)
        import logging
        logging.getLogger('forge.model_runtime').warning('Recovered orphaned VoxCPM2 worker pid=%s (owner server pid=%s dead)', pid, info.get('server_pid'))
        return {'recovered': True, 'action': 'terminated-verified-orphan', 'worker_pid': pid,
                'server_pid': info.get('server_pid')}
    if worker == 'dead' or server == 'dead':
        OWNER.unlink(missing_ok=True)
        return {'recovered': True, 'action': 'reclaimed-stale-record', 'worker_pid': pid,
                'server_pid': info.get('server_pid'), 'worker_state': worker, 'server_state': server}
    raise ProjectError('MODEL_OWNED_ELSEWHERE',
                       'The owning server is alive; refusing to forcibly unload its model.',
                       'Unload the model on the owning server, or wait for its job to finish.', retryable=True)


def service():
    load_retention()

    def sweep():
        while True:
            time.sleep(2)
            _touch_owner_heartbeat()
            if idle_due():
                try:
                    unload()
                except Exception:
                    pass
            try:
                from . import fish_runtime
                fish_runtime.sweep()
            except Exception:
                pass

    threading.Thread(target=sweep, daemon=True).start()
