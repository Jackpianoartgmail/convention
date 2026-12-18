"""Resident, serialized subprocess client for the user's known-good venv."""
import atexit
import json
import os
from pathlib import Path
import subprocess
import threading

DEFAULT_PYTHON = r'C:\Users\Jack\Desktop\ActiveProjects\CaptionX\venv\Scripts\python.exe'
from learning_pool import database_model
DEFAULT_MODEL = str(database_model())


HEADSTART_MEMORY_LIMIT = 92


def _system_memory_load():
    """Windows physical-memory usage percentage, or None when unavailable."""
    if os.name != 'nt': return None
    try:
        import ctypes
        class MemoryStatus(ctypes.Structure):
            _fields_ = [('length', ctypes.c_uint32), ('load', ctypes.c_uint32),
                        ('total_phys', ctypes.c_uint64), ('avail_phys', ctypes.c_uint64),
                        ('total_page', ctypes.c_uint64), ('avail_page', ctypes.c_uint64),
                        ('total_virtual', ctypes.c_uint64), ('avail_virtual', ctypes.c_uint64),
                        ('avail_extended_virtual', ctypes.c_uint64)]
        status = MemoryStatus(); status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.load)
    except (AttributeError, OSError, ValueError):
        pass
    return None


def _high_memory():
    load = _system_memory_load()
    return load is not None and load >= HEADSTART_MEMORY_LIMIT


class SuggesterClient:
    def __init__(self, python=None, worker=None):
        self.python = python
        self.worker = worker
        self.lock = threading.Lock()
        self.process = None
        self._headstart_source = None
        atexit.register(self.close)

    def close(self):
        process, self.process = self.process, None
        self._headstart_source = None
        if process and process.poll() is None:
            process.terminate()
            try: process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        if process:
            for stream in (process.stdin, process.stdout):
                if stream: stream.close()

    def release_headstart(self, job_id):
        """Release only the requesting job’s idle source-only worker."""
        with self.lock:
            if self._headstart_source and self._headstart_source[0] == job_id:
                self.close()

    def request(self, body, on_progress=None):
        with self.lock:
            source = None
            operation, job_id = body.get('operation'), body.get('job_id')
            if operation == 'prepare_headstart_vectors':
                name = body.get('source')
                if name not in ('pose', 'dino', 'siglip') or not isinstance(job_id, str) or not job_id or len(job_id) > 100:
                    raise ValueError('Invalid Head Start source or job')
                source = (job_id, name)
            elif operation in ('check_model', 'predict_batch') and job_id is not None:
                if not isinstance(job_id, str) or not job_id or len(job_id) > 100:
                    raise ValueError('Invalid Head Start job')
                source = (job_id, 'classifier')
            if self._headstart_source != source:
                # Source phases use a fresh process. Exiting the old process is
                # the only reliable way to release native CPU/GPU allocations.
                self.close()
            if source is not None and _high_memory():
                self.close()
                raise ValueError(f'Head Start stopped: system RAM is at least {HEADSTART_MEMORY_LIMIT}% in use. Saved vectors were kept; free memory before retrying.')
            if self.process is None or self.process.poll() is not None:
                self.close()
                python = self.python or os.environ.get('CAPTIONX_SUGGESTER_PYTHON', DEFAULT_PYTHON)
                if not Path(python).is_file():
                    raise ValueError(f'Suggester Python not found: {python}. Use the existing CaptionX venv or set CAPTIONX_SUGGESTER_PYTHON.')
                worker = Path(self.worker) if self.worker else Path(__file__).resolve().with_name('suggester_worker.py')
                env = os.environ.copy(); env['PYTHONUTF8'] = '1'
                try:
                    self.process = subprocess.Popen([python, '-u', str(worker)], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding='utf-8', text=True,
                        bufsize=1, env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                except OSError as exc:
                    raise ValueError(f'Could not start the configured suggester Python: {exc}') from exc
            self._headstart_source = source
            finished, stopped_for_memory = threading.Event(), threading.Event()
            guarded_process = self.process
            guard = None
            if source is not None:
                def monitor_memory():
                    while not finished.wait(.25):
                        if _high_memory() and guarded_process.poll() is None:
                            try:
                                stopped_for_memory.set()
                                guarded_process.terminate()
                            except OSError:
                                stopped_for_memory.clear()
                            return
                guard = threading.Thread(target=monitor_memory, daemon=True)
                guard.start()
            try:
                self.process.stdin.write(json.dumps(body, ensure_ascii=False) + '\n')
                self.process.stdin.flush()
                while True:
                    line = self.process.stdout.readline()
                    if not line:
                        if stopped_for_memory.is_set():
                            raise RuntimeError(f'Head Start stopped: system RAM reached {HEADSTART_MEMORY_LIMIT}%. Saved vectors were kept; free memory before retrying.')
                        raise RuntimeError('Suggester process stopped unexpectedly; check its environment and model files')
                    reply = json.loads(line)
                    if 'progress' in reply:
                        if on_progress is not None: on_progress(reply['progress'])
                        continue
                    break
                if stopped_for_memory.is_set():
                    raise RuntimeError(f'Head Start stopped: system RAM reached {HEADSTART_MEMORY_LIMIT}%. Saved vectors were kept; free memory before retrying.')
            except (OSError, ValueError, BrokenPipeError) as exc:
                self.close()
                raise RuntimeError(f'Suggester communication failed: {exc}') from exc
            except RuntimeError:
                self.close()
                raise
            finally:
                finished.set()
                if guard is not None: guard.join(timeout=1)
            if not reply.get('ok'):
                raise ValueError(reply.get('error') or 'Suggester failed')
            return reply['result']
