"""One report run at a time.

If a run is already going (e.g. you started it twice) a second run waits for
it to finish and then stops instead of paying for a duplicate analysis. The lock is an OS file lock,
so it is released automatically even if a run crashes.
"""
from __future__ import annotations

import os

try:
    import fcntl
    msvcrt = None
except ImportError:  # Windows
    fcntl = None
    import msvcrt
import re
import signal
import time
from datetime import datetime
from pathlib import Path

log = __import__("logging").getLogger(__name__)


class RunLock:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._fh = None
        self.waited_for: str = ""  # description of the run we waited for, if any

    def acquire(self, wait_seconds: float = 900, poll: float = 2.0, on_wait=None, stale_minutes: float = 45) -> bool:
        """Take the lock. Returns True if it was free immediately, False if we had to wait for another
        run to finish first. Raises TimeoutError if the other run is still going after `wait_seconds`."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+")
        if self._try():
            self._stamp()
            return True
        try:
            self._fh.seek(0)
            self.waited_for = self._fh.read().strip() or "another run"
        except OSError:  # Windows: the other run's lock blocks reading the file
            self.waited_for = "another run"
        if on_wait:
            on_wait(self.waited_for)
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            time.sleep(poll)
            if self._try():
                self._stamp()
                return False
            if stale_minutes and self._stale_age() > stale_minutes * 60:
                self._kill_stale()  # a run that has been going this long is hung, not working
        self._fh.close()
        self._fh = None
        raise TimeoutError(f"Another report run is still in progress after {int(wait_seconds)}s ({self.waited_for})")

    def _stale_age(self) -> float:
        try:
            return time.time() - self.path.stat().st_mtime
        except OSError:
            return 0.0

    def _kill_stale(self) -> None:
        """Stop a run that has been holding the lock far too long (it is hung, e.g. the Mac slept mid-download)."""
        m = re.search(r"pid (\d+)", self.waited_for or "")
        if not m:
            return
        pid = int(m.group(1))
        if pid == os.getpid():
            return
        age = int(self._stale_age() // 60)
        for sig in (signal.SIGTERM, signal.SIGKILL) if hasattr(signal, "SIGKILL") else (signal.SIGTERM,):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                return
            except OSError:  # PermissionError, or Windows' error for a process that is already gone
                return
            log.warning("Stopped a stuck report run (pid %d, %d min old, %s) so this run can continue", pid, age, sig.name)
            time.sleep(3)
            if os.name == "nt":  # os.kill(pid, 0) would terminate the process on Windows, not just check it
                return
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return

    def release(self) -> None:
        if self._fh:
            if fcntl:
                fcntl.flock(self._fh, fcntl.LOCK_UN)
            else:
                try:
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            self._fh.close()
            self._fh = None

    def _try(self) -> bool:
        if fcntl:
            try:
                fcntl.flock(self._fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                return False
        try:  # Windows: lock the first byte of the file
            self._fh.seek(0)
            msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _stamp(self) -> None:
        self._fh.seek(0)
        self._fh.truncate()
        self._fh.write(f"pid {os.getpid()}, started {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        self._fh.flush()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()
        return False
