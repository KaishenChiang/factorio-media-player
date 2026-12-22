"""Isolated desktop workers with durable events and process-tree cancellation."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid
import sys

from .desktop_runtime import worker_command, worker_environment, read_config
from .product import NAME


def stop_process_tree(process):
    if process.poll() is not None:
        return
    if os.name == 'nt':
        # The PID belongs to the worker created by this application. /T includes
        # its FFmpeg, separation worker and CPU fitting children.
        subprocess.run([str(Path(os.environ['SystemRoot']) / 'System32/taskkill.exe'),
                        '/PID', str(process.pid), '/T', '/F'],
            capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    else:
        import signal
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


class DesktopJob:
    def __init__(self, request, event_callback, *, jobs_dir=None, config=None):
        self.request = dict(request)
        self.callback = event_callback
        self.config = read_config() if config is None else config
        root = Path(jobs_dir or Path(os.environ.get('LOCALAPPDATA', Path.home())) / NAME / 'jobs').expanduser().resolve()
        self.folder = root / (time.strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:8])
        self.folder.mkdir(parents=True, exist_ok=False)
        self.events_file = self.folder / 'events.jsonl'
        self.log_file = self.folder / 'conversion.log'
        self.request_path = self.folder / 'request.json'
        self.confirmation_file = self.folder / 'continue.requested'
        self.request.update(events_file=str(self.events_file), log_file=str(self.log_file),
                            cancel_file=str(self.folder / 'cancel.requested'),
                            confirmation_file=str(self.confirmation_file))
        self.request_path.write_text(json.dumps(self.request, ensure_ascii=False, indent=2), encoding='utf-8')
        self.process = None
        self.thread = None
        self.cancelled = threading.Event()
        self.finished = threading.Event()

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def cancel(self):
        self.cancelled.set()
        Path(self.request['cancel_file']).touch()
        if self.process is not None:
            stop_process_tree(self.process)

    def _run(self):
        terminal = False
        try:
            command = worker_command(self.request_path, self.config)
            with self.log_file.open('a', encoding='utf-8', buffering=1) as log:
                kwargs = dict(stdout=log, stderr=subprocess.STDOUT, env=worker_environment(self.config),
                              cwd=str(self.folder), stdin=subprocess.DEVNULL)
                if os.name == 'nt':
                    kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                else:
                    kwargs['start_new_session'] = True
                if self.cancelled.is_set():
                    return
                # Frozen GUI DLL lookup must not leak into an independent
                # Python/CUDA runtime. Restore the GUI setting immediately.
                frozen_windows = os.name == 'nt' and getattr(sys, 'frozen', False)
                if frozen_windows:
                    import ctypes
                    ctypes.windll.kernel32.SetDllDirectoryW(None)
                try:
                    self.process = subprocess.Popen(command, **kwargs)
                finally:
                    if frozen_windows:
                        ctypes.windll.kernel32.SetDllDirectoryW(str(sys._MEIPASS))
                offset = 0
                pending = b''
                exited = False
                while True:
                    if self.cancelled.is_set():
                        stop_process_tree(self.process)
                    if self.events_file.exists():
                        with self.events_file.open('rb') as stream:
                            stream.seek(offset)
                            pending += stream.read()
                            offset = stream.tell()
                        lines = pending.split(b'\n')
                        pending = lines.pop()
                        for line in lines:
                            if not line.strip():
                                continue
                            event = json.loads(line.decode('utf-8'))
                            terminal |= event.get('kind') in ('done', 'error', 'cancelled')
                            self.callback(event)
                    if self.process.poll() is not None:
                        if exited:
                            break
                        # One final drain after observing process exit covers
                        # an event written between the last read and poll.
                        exited = True
                        continue
                    time.sleep(.12)
            if not terminal:
                self.callback(dict(kind='cancelled' if self.cancelled.is_set() else 'error',
                    message='已停止，已完成的音频阶段保留，可用相同参数继续。' if self.cancelled.is_set() else
                    '转换进程提前退出，请查看日志。', log_file=str(self.log_file)))
        except Exception as exc:
            if self.process is not None and self.process.poll() is None:
                stop_process_tree(self.process)
            self.callback(dict(kind='error', message=str(exc), log_file=str(self.log_file)))
        finally:
            if self.cancelled.is_set() and not terminal:
                # A cancellation before process creation still needs a terminal
                # event so the GUI unlocks its parameter controls.
                if self.process is None:
                    self.callback(dict(kind='cancelled', message='已停止。', log_file=str(self.log_file)))
            self.finished.set()
