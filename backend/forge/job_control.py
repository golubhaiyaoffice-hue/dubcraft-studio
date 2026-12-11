"""Durable process identity and conservative recovery; never resumes inference."""
import os, uuid, ctypes, threading, time
from pathlib import Path
from .atomicio import read_json, atomic_write_json
from .manifest import iso_now
from .project import require_project, load_state, save_state, ProjectError
SESSION=uuid.uuid4().hex
LOCK=threading.RLock()


def identity(pid):
 try:
  if os.name != 'nt': return Path(f'/proc/{pid}/stat').read_text().split()[21]
  k=ctypes.WinDLL('kernel32',use_last_error=True); k.OpenProcess.restype=ctypes.c_void_p
  k.GetProcessTimes.argtypes=[ctypes.c_void_p]+[ctypes.c_void_p]*4;k.CloseHandle.argtypes=[ctypes.c_void_p]
  h=k.OpenProcess(0x1000,False,int(pid))
  if not h:return None
  exit_code=ctypes.c_ulong();k.GetExitCodeProcess.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
  if not k.GetExitCodeProcess(h,ctypes.byref(exit_code)) or exit_code.value!=259:k.CloseHandle(h);return None
  times=[ctypes.c_ulonglong() for _ in range(4)]
  ok=k.GetProcessTimes(h,*[ctypes.byref(t) for t in times]);k.CloseHandle(h)
  return str(times[0].value) if ok else None
 except Exception:return None

def liveness(pid, token):
 """Return 'alive' | 'dead' | 'unverified' for a pid + creation-token pair.

 'dead' covers: process missing, exited, or token mismatch (pid reuse).
 'unverified' covers: process exists but the token cannot be checked (errors).
 Never returns 'alive' unless the recorded token matches the process creation time.
 """
 if not pid:
  return 'unverified'
 try:
  t = identity(int(pid))
 except Exception:
  return 'unverified'
 if t is not None:
  return 'alive' if t == token else 'dead'
 # identity() returned None: distinguish "process gone" (safe to reclaim) from
 # "process exists but is unreadable" (must not reclaim blindly).
 return 'dead' if _process_gone(pid) else 'unverified'


def _process_gone(pid):
 """True only if the OS reports the pid does not exist."""
 try:
  if os.name == 'nt':
   k = ctypes.WinDLL('kernel32', use_last_error=True)
   k.OpenProcess.restype = ctypes.c_void_p
   k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
   k.CloseHandle.argtypes = [ctypes.c_void_p]
   h = k.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
   if not h:
    return ctypes.get_last_error() == 87  # 87 = ERROR_INVALID_PARAMETER: no such process
   try:
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.WaitForSingleObject.restype = ctypes.c_uint32
    # A terminated Windows process can still have a handle while a child or debugger retains it.
    return k.WaitForSingleObject(h, 0) == 0
   finally:
    k.CloseHandle(h)
  return not Path(f'/proc/{pid}').exists()
 except Exception:
  return False


_JOB_LOCK = threading.Lock()
_JOB_HANDLE = None


def _service_job():
 """One Windows job object whose close kills its members (INV-LEAK).

 A worker is a plain child process. Without a job object, anything that ends the
 service abruptly (crash, Task Manager, a lost desktop window) leaves that worker
 computing with no owner - the reported runaway CPU. Assigning every worker here
 makes the kernel end it with the service, whatever ends the service.
 """
 global _JOB_HANDLE
 if os.name != 'nt':
  return None
 with _JOB_LOCK:
  if _JOB_HANDLE:
   return _JOB_HANDLE
  try:
   k = ctypes.WinDLL('kernel32', use_last_error=True)
   k.CreateJobObjectW.restype = ctypes.c_void_p
   k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
   handle = k.CreateJobObjectW(None, None)
   if not handle:
    return None

   class BasicLimits(ctypes.Structure):
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64),
                ('PerJobUserTimeLimit', ctypes.c_int64),
                ('LimitFlags', ctypes.c_uint32),
                ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t),
                ('ActiveProcessLimit', ctypes.c_uint32),
                ('Affinity', ctypes.c_size_t),
                ('PriorityClass', ctypes.c_uint32),
                ('SchedulingClass', ctypes.c_uint32)]

   class IoCounters(ctypes.Structure):
    _fields_ = [('ReadOperationCount', ctypes.c_uint64),
                ('WriteOperationCount', ctypes.c_uint64),
                ('OtherOperationCount', ctypes.c_uint64),
                ('ReadTransferCount', ctypes.c_uint64),
                ('WriteTransferCount', ctypes.c_uint64),
                ('OtherTransferCount', ctypes.c_uint64)]

   class ExtendedLimits(ctypes.Structure):
    # JobObjectExtendedLimitInformation (class 9) is the extended structure, not
    # the basic one; a short buffer makes the call fail with ERROR_BAD_LENGTH.
    _fields_ = [('BasicLimitInformation', BasicLimits),
                ('IoInfo', IoCounters),
                ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t),
                ('PeakJobMemoryUsed', ctypes.c_size_t)]

   limits = ExtendedLimits()
   limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
   k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
   if not k.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
    k.CloseHandle(ctypes.c_void_p(handle))
    return None
   _JOB_HANDLE = handle
   return handle
  except Exception:
   return None


def join_service_job(pid):
 """Put a spawned worker in the service job. Returns False when unavailable."""
 if os.name != 'nt':
  return False
 handle = _service_job()
 if not handle:
  return False
 try:
  k = ctypes.WinDLL('kernel32', use_last_error=True)
  k.OpenProcess.restype = ctypes.c_void_p
  k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
  k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
  k.CloseHandle.argtypes = [ctypes.c_void_p]
  proc = k.OpenProcess(0x0100 | 0x0200, False, int(pid))  # SET_QUOTA | TERMINATE
  if not proc:
   return False
  try:
   return bool(k.AssignProcessToJobObject(handle, proc))
  finally:
   k.CloseHandle(proc)
 except Exception:
  return False

def owned_alive(info):
 return liveness((info or {}).get('pid'), (info or {}).get('token')) == 'alive'

def completed(root):
 import wave,hashlib
 count=0
 for f in (root/'takes').glob('L*.json'):
  t=read_json(f,{}) or {};wav=root/'takes/audio'/f.with_suffix('.wav').name
  try:
   with wave.open(str(wav)) as w: valid=w.getnframes()>0
   valid=valid and t.get('status') in ('generated','approved','fitted','placed') and t.get('wav_sha256')==hashlib.sha256(wav.read_bytes()).hexdigest()
   count+=bool(valid)
  except Exception:pass
 return count

def reconcile(root):
 with LOCK:
  state=read_json(root/'state.json',{}) or {}
  if state.get('status')!='running':return state
  run=read_json(root/'work/jobs/active-run.json',{}) or {}
  # An active owner or known surviving worker is not ours to interrupt.
  if owned_alive(run.get('owner')) or owned_alive(run.get('worker')):return state
  legacy=state.get('job') or {}
  lock=read_json(root/'work/locks/gpu.lock',{}) or {}
  legacy_pid=legacy.get('pid') or lock.get('pid')
  if not run and legacy_pid and identity(legacy_pid):return state
  state['status']='interrupted';state['current_line']=None
  state.setdefault('progress',{}).update(done=completed(root),label='Interrupted — Ready to resume')
  state['job']={};state['updated_at']=iso_now();atomic_write_json(root/'state.json',state)
  run.update(status='interrupted',finished_at=iso_now());atomic_write_json(root/'work/jobs/active-run.json',run)
  return state

def begin(slug,tool):
 root=require_project(slug);reconcile(root)
 lock=root/'work/jobs/owner.lock';lock.parent.mkdir(parents=True,exist_ok=True)
 if lock.exists():
  try:old=read_json(lock,{}) or {}
  except ValueError:old={}
  if not old and time.time()-lock.stat().st_mtime<10:raise ProjectError('PROJECT_BUSY','Another process is acquiring this project')
  if owned_alive(old):raise ProjectError('PROJECT_BUSY','Another process owns this project')
  lock.unlink(missing_ok=True)
 try:
  with lock.open('x') as f:
   import json
   json.dump({'pid':os.getpid(),'token':identity(os.getpid())},f);f.flush();os.fsync(f.fileno())
 except FileExistsError:raise ProjectError('PROJECT_BUSY','Another process claimed this project')
 (root/"work/jobs/control.json").unlink(missing_ok=True)
 run={'session':SESSION,'run_id':uuid.uuid4().hex,'owner':{'pid':os.getpid(),'token':identity(os.getpid())},'tool':tool,'status':'running','heartbeat':iso_now()}
 atomic_write_json(root/'work/jobs/active-run.json',run)
 state=load_state(slug)
 # B-09: state.job must identify the job on its own (tool, pid, start time), not
 # only "something is running". A reader that never opens active-run.json still
 # needs to know what is running and since when.
 state['job']={'run_id':run['run_id'],'session':SESSION,'tool':tool,
               'pid':os.getpid(),'started_at':iso_now(),'status':'running'}
 save_state(slug,state)
 return run

def worker(slug,pid):
 p=require_project(slug)/'work/jobs/active-run.json';r=read_json(p,{}) or {};r.update(worker={'pid':pid,'token':identity(pid)},heartbeat=iso_now());atomic_write_json(p,r)

def request(slug,action):
 """Request a cooperative stop for the running stage.

 Pause is only offered where it is real (TTS finishes the current line). Cancel
 is offered for every stage that actually polls for it: TTS, ASR (both the
 single-pass and windowed runners) and separation. Asking to pause a stage that
 cannot pause is refused instead of pretending.
 """
 if action not in ('pause','cancel'):raise ProjectError('JOB_CONTROL_INVALID','Use pause or cancel')
 with LOCK:
  state=load_state(slug)
  if state.get('status')!='running':
   raise ProjectError('JOB_NOT_RUNNING','No active job',
                      'Check GET /api/jobs for the real job state before sending control.')
  stage=state.get('stage')
  if action=='pause' and stage!='tts':
   raise ProjectError('JOB_CONTROL_UNSUPPORTED',
                      'Pause is only available during speech generation.',
                      'Cancel this stage instead; completed artifacts are reused when you run it again.')
  atomic_write_json(require_project(slug)/'work/jobs/control.json',{'action':action,'stage':stage,'requested_at':iso_now()})
  state.setdefault('job',{})['control']=action
  state.setdefault('progress',{})['label']=(action.capitalize()+' requested — finishing current line' if action=='pause' else action.capitalize()+' requested')
  save_state(slug,state)
 return {'requested':action,'stage':stage,
         'note':('Pause takes effect after the current line.' if action=='pause' else 'The running process is stopped and partial output is removed.')}

def finish(slug,status):
 p=require_project(slug)/'work/jobs/active-run.json';r=read_json(p,{}) or {};r.update(status=status,worker=None,heartbeat=iso_now());atomic_write_json(p,r)
 lock=require_project(slug)/'work/jobs/owner.lock'
 if (read_json(lock,{}) or {}).get('token')==identity(os.getpid()):lock.unlink(missing_ok=True)

 # end

def control(slug):
 return (read_json(require_project(slug)/'work/jobs/control.json',{}) or {}).get('action')
