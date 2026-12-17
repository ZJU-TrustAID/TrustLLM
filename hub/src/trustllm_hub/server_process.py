"""Linux ownership records for chapter sessions. Never infer ownership from a port."""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from typing import IO

LINUX = sys.platform.startswith("linux")
if LINUX:
    import fcntl

log = logging.getLogger(__name__)
MARKER = "TRUSTLLM_SERVER_INSTANCE"


def _stat(pid: int) -> tuple[str, int, int, int]:
    # comm may itself contain spaces or parentheses.
    fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b") ", 1)[1].split()
    return fields[0].decode(), int(fields[2]), int(fields[3]), int(fields[19])


def _members(group: int):
    for name in os.listdir("/proc"):
        if not name.isdecimal():
            continue
        pid = int(name)
        try:
            if os.getpgid(pid) == group:
                state, pgid, session, _ = _stat(pid)
                if pgid == session == group and state not in ("Z", "X"):
                    yield pid
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue


def _listening(group: int, port: int) -> bool:
    # conda run may be the session leader while a child holds the socket.
    sockets = set()
    for row in Path("/proc/net/tcp").read_text().splitlines()[1:]:
        fields = row.split()
        addr, number = fields[1].split(":")
        if fields[3] == "0A" and addr in ("0100007F", "00000000") and int(number, 16) == port:
            sockets.add(f"socket:[{fields[9]}]")
    if not sockets:
        return False
    for pid in _members(group):
        try:
            for fd in Path(f"/proc/{pid}/fd").iterdir():
                try:
                    if os.readlink(fd) in sockets:
                        return True
                except FileNotFoundError:
                    continue
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return False


@dataclass
class ServerProcess:
    path: Path
    port: int
    directory: Path
    lock: IO | None = None
    child: subprocess.Popen | None = None
    pid: int = 0
    ticks: int = 0
    token: str = ""

    def acquire(self) -> bool:
        if not LINUX:
            return True
        handle = self.path.with_suffix(".lock").open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            return False
        self.lock = handle
        return True

    def release(self) -> None:
        if self.lock:
            self.lock.close()
            self.lock = None

    def launch(self, command, env, output) -> subprocess.Popen:
        self.token = secrets.token_hex(32)
        env[MARKER] = self.token
        self.child = subprocess.Popen(command, cwd=str(self.directory), env=env,
                                      stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        self.pid = self.child.pid
        if LINUX:
            try:
                self.ticks = _stat(self.pid)[3]
                record = dict(pid=self.pid, ticks=self.ticks, token=self.token, port=self.port,
                              directory=str(self.directory), workspace=str(self.path.resolve()))
                with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as tmp:
                    json.dump(record, tmp)
                os.replace(tmp.name, self.path)
            except OSError:
                log.exception("Cannot persist %s; keeping live child under local management", self.path)
        return self.child

    def _matches(self) -> bool:
        state, group, session, ticks = _stat(self.pid)
        proc = Path(f"/proc/{self.pid}")
        return (state not in ("Z", "X") and group == session == self.pid and ticks == self.ticks
                and proc.stat().st_uid == os.getuid() and (proc / "cwd").resolve() == self.directory
                and f"{MARKER}={self.token}".encode() in (proc / "environ").read_bytes().split(b"\0"))

    def matches_record(self) -> bool:
        if not LINUX or not self.path.exists():
            return False
        data = json.loads(self.path.read_text())
        if not isinstance(data, dict):
            return False
        pid = data.get("pid")
        if type(pid) is not int or not 1 < pid < 2**31:
            return False
        self.pid = pid
        self.ticks = data.get("ticks")
        self.token = data.get("token")
        try:
            state, _, _, ticks = _stat(pid)
        except (FileNotFoundError, ProcessLookupError):
            self.path.unlink(missing_ok=True)
            return False
        if ticks != self.ticks or state in ("Z", "X"):
            self.path.unlink(missing_ok=True)
            return False
        return (data.get("workspace") == str(self.path.resolve())
                and data.get("directory") == str(self.directory) and data.get("port") == self.port
                and isinstance(self.token, str) and len(self.token) == 64
                and self._matches())

    def recover(self) -> bool:
        return self.matches_record() and _listening(self.pid, self.port)

    def alive(self) -> bool:
        if self.child is not None:
            return self.child.poll() is None
        try:
            return self._matches()
        except (FileNotFoundError, ProcessLookupError):
            return False

    def group_running(self) -> bool:
        if self.child:
            self.child.poll()
        if LINUX:
            return any(_members(self.pid))
        try:
            os.killpg(self.pid, 0)
            return True
        except ProcessLookupError:
            return False

    def terminate(self) -> bool:
        # Never signal a stale PID or a replacement listening on the old port.
        if not self.alive():
            return not self.group_running()
        for sig, timeout in ((signal.SIGTERM, 15), (signal.SIGKILL, 3)):
            if sig == signal.SIGKILL and LINUX:
                # A wrapper can exit first. Verify remaining group members before escalation.
                members = list(_members(self.pid))
                if not members:
                    return True
                for pid in members:
                    env = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
                    if f"{MARKER}={self.token}".encode() not in env:
                        return False
            try:
                os.killpg(self.pid, sig)
            except ProcessLookupError:
                pass
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if not self.group_running():
                    if self.child:
                        self.child.wait(timeout=1)
                    return True
                time.sleep(0.1)
        return False
