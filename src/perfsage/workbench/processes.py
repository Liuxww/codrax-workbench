"""Registered process trees, launch gates and workspace dispatcher locks."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from threading import RLock


def process_identity(pid):
    import psutil
    try:return format(psutil.Process(pid).create_time(),'.6f')
    except psutil.NoSuchProcess:return None


def process_alive(pid,identity):
    return bool(pid and identity and process_identity(pid)==identity)


class DispatcherLock:
    def __init__(self,path):self.path=Path(path);self.file=None
    def acquire(self):
        self.file=self.path.open('a+b')
        if self.path.stat().st_size==0:self.file.write(b'0');self.file.flush()
        self.file.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except (OSError,IOError):
            self.file.close();self.file=None
            raise RuntimeError('workbench scheduler already owns this workspace')
    def close(self):
        if self.file is not None:
            self.file.close();self.file=None


class WindowsJob:
    """Kernel job ownership includes grandchildren before the worker gate opens."""
    def __init__(self,process_limit=0,*,memory_bytes=0,cpu_seconds=0):
        import ctypes
        from ctypes import wintypes as w
        self.ctypes=ctypes
        self.kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes=[w.LPVOID,w.LPCWSTR]
        self.kernel.CreateJobObjectW.restype=w.HANDLE
        self.kernel.SetInformationJobObject.argtypes=[w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD]
        self.kernel.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE]
        self.kernel.TerminateJobObject.argtypes=[w.HANDLE,w.UINT]
        self.kernel.CloseHandle.argtypes=[w.HANDLE]
        class Basic(ctypes.Structure):
            _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),('flags',w.DWORD),
                      ('min_working',ctypes.c_size_t),('max_working',ctypes.c_size_t),
                      ('active',w.DWORD),('affinity',ctypes.c_size_t),('priority',w.DWORD),('scheduling',w.DWORD)]
        class IO(ctypes.Structure):
            _fields_=[(name,ctypes.c_uint64) for name in ('read_ops','write_ops','other_ops','read','write','other')]
        class Extended(ctypes.Structure):
            _fields_=[('basic',Basic),('io',IO),('process_memory',ctypes.c_size_t),
                      ('job_memory',ctypes.c_size_t),('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
        self.handle=self.kernel.CreateJobObjectW(None,None)
        if not self.handle:raise ctypes.WinError(ctypes.get_last_error())
        limits=Extended();limits.basic.flags=0x2000 # KILL_ON_JOB_CLOSE; no breakaway
        if process_limit:limits.basic.flags|=0x8;limits.basic.active=process_limit
        if memory_bytes:limits.basic.flags|=0x200;limits.job_memory=memory_bytes
        if cpu_seconds:limits.basic.flags|=0x2;limits.basic.process_time=int(cpu_seconds*10000000)
        if not self.kernel.SetInformationJobObject(self.handle,9,ctypes.byref(limits),ctypes.sizeof(limits)):
            self.close();raise ctypes.WinError(ctypes.get_last_error())
    def assign(self,process):
        if not self.kernel.AssignProcessToJobObject(self.handle,int(process._handle)):
            raise self.ctypes.WinError(self.ctypes.get_last_error())
    def assign_pid(self,pid):
        """Adopt a gated interpreter created by a Windows venv launcher."""
        from ctypes import wintypes as w
        open_process=self.kernel.OpenProcess
        open_process.argtypes=[w.DWORD,w.BOOL,w.DWORD];open_process.restype=w.HANDLE
        inside=self.kernel.IsProcessInJob
        inside.argtypes=[w.HANDLE,w.HANDLE,self.ctypes.POINTER(w.BOOL)];inside.restype=w.BOOL
        handle=open_process(0x1000|0x100|0x1,False,pid)
        if not handle:raise self.ctypes.WinError(self.ctypes.get_last_error())
        try:
            member=w.BOOL()
            if not inside(handle,self.handle,self.ctypes.byref(member)):
                raise self.ctypes.WinError(self.ctypes.get_last_error())
            if not member.value and not self.kernel.AssignProcessToJobObject(self.handle,handle):
                raise self.ctypes.WinError(self.ctypes.get_last_error())
        finally:self.kernel.CloseHandle(handle)
    def terminate(self):self.kernel.TerminateJobObject(self.handle,1)
    def active_processes(self):
        import ctypes
        from ctypes import wintypes as w
        class Accounting(ctypes.Structure):
            _fields_=[('user',ctypes.c_int64),('kernel',ctypes.c_int64),
                ('period_user',ctypes.c_int64),('period_kernel',ctypes.c_int64),
                ('faults',w.DWORD),('total',w.DWORD),('active',w.DWORD),('terminated',w.DWORD)]
        query=self.kernel.QueryInformationJobObject
        query.argtypes=[w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD,ctypes.POINTER(w.DWORD)]
        query.restype=w.BOOL
        result=Accounting()
        if not query(self.handle,1,ctypes.byref(result),ctypes.sizeof(result),None):
            raise ctypes.WinError(ctypes.get_last_error())
        return result.active
    def close(self):
        if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None


def _resume_windows_process(pid):
    """Resume the initial thread only after its suspended process owns a Job.

    Popen closes the primary thread handle; Toolhelp locates that thread without
    resuming a venv redirector early enough to create an unowned interpreter.
    """
    import ctypes
    from ctypes import wintypes as w
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    class ThreadEntry(ctypes.Structure):
        _fields_=[('size',w.DWORD),('usage',w.DWORD),('thread',w.DWORD),('process',w.DWORD),
                  ('base_priority',w.LONG),('delta_priority',w.LONG),('flags',w.DWORD)]
    kernel.CreateToolhelp32Snapshot.argtypes=[w.DWORD,w.DWORD]
    kernel.CreateToolhelp32Snapshot.restype=w.HANDLE
    kernel.Thread32First.argtypes=[w.HANDLE,ctypes.POINTER(ThreadEntry)]
    kernel.Thread32Next.argtypes=[w.HANDLE,ctypes.POINTER(ThreadEntry)]
    kernel.OpenThread.argtypes=[w.DWORD,w.BOOL,w.DWORD];kernel.OpenThread.restype=w.HANDLE
    kernel.ResumeThread.argtypes=[w.HANDLE];kernel.ResumeThread.restype=w.DWORD
    kernel.CloseHandle.argtypes=[w.HANDLE]
    snapshot=kernel.CreateToolhelp32Snapshot(0x4,0) # TH32CS_SNAPTHREAD
    if snapshot==w.HANDLE(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry=ThreadEntry();entry.size=ctypes.sizeof(entry)
        found=kernel.Thread32First(snapshot,ctypes.byref(entry))
        while found:
            if entry.process==pid:
                handle=kernel.OpenThread(0x2,False,entry.thread) # THREAD_SUSPEND_RESUME
                if not handle:raise ctypes.WinError(ctypes.get_last_error())
                try:
                    if kernel.ResumeThread(handle)==0xffffffff:raise ctypes.WinError(ctypes.get_last_error())
                finally:kernel.CloseHandle(handle)
                return
            found=kernel.Thread32Next(snapshot,ctypes.byref(entry))
        raise RuntimeError('suspended worker primary thread is unavailable')
    finally:kernel.CloseHandle(snapshot)


class ProcessTree:
    def __init__(self,command,*,log_path=None,memory_bytes=0,process_limit=0,cwd=None,env=None):
        self.stop_lock=RLock();self.closed=False;self.members={};self.exit_confirmed=False
        self.memory_budget_bytes=memory_bytes
        self.log=Path(log_path).open('ab') if log_path is not None else None
        self.job=None;self.peak_rss=0;self.peak_uss=0;self.started=time.monotonic()
        try:
            if os.name=='nt':self.job=WindowsJob(process_limit)
            self.process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=self.log or subprocess.PIPE,
                stderr=self.log or subprocess.PIPE,cwd=cwd,**({'env':env} if env is not None else {}),
                start_new_session=os.name!='nt',creationflags=(subprocess.CREATE_NO_WINDOW|0x4) if os.name=='nt' else 0)
            self.identity=process_identity(self.process.pid)
            if os.name=='nt':
                self.job.assign(self.process)
                _resume_windows_process(self.process.pid)
        except BaseException:
            if hasattr(self,'process'):self.process.kill();self.process.wait()
            self.close();raise
    @property
    def pid(self):return self.process.pid
    def release(self,token,*,summary_model=None,compute_pool=None):
        payload={'gate':token}
        if summary_model is not None:payload['summary_model']=summary_model
        if compute_pool is not None:payload['compute_pool']=compute_pool
        self.process.stdin.write((json.dumps(payload)+'\n').encode());self.process.stdin.flush()
        self.process.stdin.close()
    def sample(self):
        from ..process_resources import sample_tree
        def remember(process):
            import psutil
            if process.pid==self.pid:return
            try:self.members[(process.pid,process.create_time())]=process
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
        self.members={key:process for key,process in self.members.items() if process.is_running()}
        sample=sample_tree(self.pid if process_alive(self.pid,self.identity) else None,
            known=tuple(self.members.values()),on_process=remember)
        self.peak_rss=max(self.peak_rss,sample['rss_bytes'])
        self.peak_uss=max(self.peak_uss,sample['uss_bytes'])
        sample.update(peak_rss_bytes=self.peak_rss,peak_uss_bytes=self.peak_uss,
                      memory_budget_bytes=self.memory_budget_bytes,
                      elapsed_seconds=time.monotonic()-self.started)
        return sample
    def terminate(self):
        with self.stop_lock:
            if self.closed or self.stopped():return
            if self.job:self.job.terminate()
            elif process_alive(self.pid,self.identity):os.killpg(self.pid,signal.SIGKILL)
            if not self.job and self.members:
                import psutil
                owned=list(self.members.values())
                for member in reversed(owned):
                    try:
                        for child in member.children(recursive=True):child.kill();owned.append(child)
                        member.kill()
                    except psutil.NoSuchProcess:pass
                _,alive=psutil.wait_procs(owned,timeout=2)
                if alive:raise RuntimeError('owned worker descendants did not exit')
            self.process.wait(timeout=10)
            if self.job:
                # TerminateJobObject is asynchronous: the root exiting does
                # not prove descendants released inherited files and handles.
                deadline=time.monotonic()+10
                while self.job.active_processes():
                    if time.monotonic()>=deadline:
                        raise RuntimeError('owned Windows Job descendants did not exit after termination')
                    time.sleep(.01)
    def poll_stopped(self):
        """Observe exit without waiting for another thread to finish termination."""
        if not self.stop_lock.acquire(blocking=False):return None
        try:return self.stopped()
        finally:self.stop_lock.release()

    def stopped(self):
        with self.stop_lock:
            if self.closed:return self.exit_confirmed
            if self.process.poll() is None:return False
            if self.job:return self.job.active_processes()==0
            if any(process.is_running() for process in self.members.values()):return False
            # A vanished root alone does not prove descendants are gone. Do not
            # signal a potentially reused process group when the owner has exited.
            try:os.killpg(self.pid,0)
            except ProcessLookupError:return True
            except PermissionError:return False
            return False
    def close(self):
        with self.stop_lock:
            if self.closed:return
            # Retain confirmed tree exit before dropping the Windows Job handle.
            # A concurrent stop observer must not fall into the POSIX path after
            # close, or infer descendant exit from the root process alone.
            self.exit_confirmed=hasattr(self,'process') and self.stopped()
            self.closed=True
            if self.job:self.job.close();self.job=None
            if getattr(self,'log',None):self.log.close()


def worker_command(store,job_id,attempt,token):
    return [sys.executable,'-m','perfsage.workbench.worker',str(store.root),job_id,str(attempt),token]
