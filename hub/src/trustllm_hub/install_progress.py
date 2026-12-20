"""Per-launch progress for the Hub's background chapter workers."""
from contextvars import ContextVar
from pathlib import Path
import re
import threading
import time

current_job = ContextVar("current_job", default=None)


def clean(text):
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = re.sub(r"(https?://)[^/\s]+@", r"\1***@", text)
    text = re.sub(r"(https?://[^?\s]+)\?\S+", r"\1?***", text)
    text = re.sub(r"(?i)(authorization[\x22']?\s*[:=]\s*).*", r"\1***", text)
    text = re.sub(r"(?i)((?:token|password|secret|api[_-]?key)[\x22']?\s*[:=]\s*)\S+", r"\1***", text)
    return re.sub(r"(?:gh[pousr]_|github_pat_|hf_|sk-)[\w-]{8,}", "***", text)


class InstallJob:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.begin = self.offset = path.stat().st_size if path.exists() else 0
        self.lock = threading.RLock()
        self.start = self.activity = time.monotonic()
        self.end = None
        self.step = 1
        self.cloning = False
        self.reused = []
        self.error = self.detail = ""
        self.percent = None
        self.tail = []
        self.reused_bytes = 0

    def advance(self, step, reused=()):
        with self.lock:
            if step > self.step:
                self.step = step
                self.activity = time.monotonic()
                self.detail = ""
                self.percent = None
                self.reused.extend(reused)

    def parse(self, line):
        if not line:
            return
        self.tail.append(line[:1000])
        del self.tail[:-120]
        marker = re.fullmatch(r"\[hub-stage\] ([345])", line)
        wheel = re.fullmatch(r"\[hub-wheel\] (waiting|reused|downloading|downloaded|direct) (\d+) (\d+) (\S+)", line)
        if wheel and self.step <= 4:
            self.advance(4)
            state, done, total, name = wheel.groups()
            self.percent = min(100, int(done) * 100 // int(total)) if int(total) else None
            if state == "reused":
                self.reused_bytes += int(done)
            size = f" · {int(done) / 1e6:.1f} MB" if int(done) else ""
            self.detail = f"[{state}] {name[:90]}{size}"
        elif marker:
            self.advance(int(marker[1]))
        elif self.step == 1:
            git = re.search(r"(Receiving objects|Resolving deltas|Updating files):\s*(\d+)%", line)
            if git:
                self.detail = line[:160]
                self.percent = int(git[2])
        elif self.step == 2 and "hub 自动执行" in line:
            self.advance(3)
        elif self.step in (3, 4) and re.search(r"^>>> (Checking |环境自检|自检|准备 AutoDAN)", line):
            self.advance(5)
        elif self.step in (3, 4):
            package = re.search(r"Downloading (?:https?://\S+/)?([^/\s]+)(?: \(([^)]+)\))?", line)
            bar = re.search(r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?) ([kMGT]?B)\s+([\d.]+ [kMGT]?B/s)", line)
            if package:
                self.advance(4)
                self.detail = re.split(r"-(?:py|cp)\d+.*\.whl", package[1])[0][:90] + "  " + (package[2] or "")
                self.percent = None
            elif bar and float(bar[2]):
                self.detail = self.detail.split(" · ")[0] + " · " + bar[0]
                self.percent = min(100, int(float(bar[1]) * 100 / float(bar[2])))
            elif line.startswith(("Collecting ", "Installing collected packages", "Building wheel", "Using cached")):
                self.advance(4)
                self.detail = line.split(".whl")[0][:100]
                self.percent = None

    def read(self, final=False):
        with self.lock:
            if self.end or not self.path.exists():
                return
            with self.path.open("rb") as stream:
                stream.seek(self.offset)
                data = stream.read()
            if not final:
                data = data[:max(data.rfind(b"\n"), data.rfind(b"\r")) + 1]
            if data:
                self.offset += len(data)
                self.activity = time.monotonic()
                for line in data.decode(errors="replace").splitlines():
                    self.parse(clean(line.strip()))

    def logs(self):
        with self.lock:
            self.read()
            length = self.offset - self.begin
        if not length:
            return ""
        with self.path.open("rb") as stream:
            stream.seek(self.begin)
            return clean(stream.read(length).decode(errors="replace")).replace("\r", "\n")

    def run(self, launch):
        token = current_job.set(self)
        try:
            launch()
        except Exception as exc:
            self.error = clean(str(exc) or type(exc).__name__)[:1200]
        finally:
            current_job.reset(token)
            with self.lock:
                try:
                    self.read(final=True)
                finally:
                    self.end = time.monotonic()

    def snapshot(self):
        with self.lock:
            self.read()
            now = self.end or time.monotonic()
            return dict(step=self.step, elapsed=int(now-self.start), idle=int(now-self.activity),
                        reused=list(self.reused), reused_bytes=self.reused_bytes,
                        detail=self.detail, percent=self.percent,
                        error=self.error, lines=self.tail.copy())
