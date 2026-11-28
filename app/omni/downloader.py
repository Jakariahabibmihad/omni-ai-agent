"""Download .gguf models from Hugging Face into ~/Omni_AI_Agent/engine/models (resumable)."""
import re
import time

import requests
from PyQt6.QtCore import QThread, pyqtSignal

from . import config

REPO_RE = re.compile(r"^[A-Za-z0-9][\w.\-]*/[A-Za-z0-9][\w.\-]*$")
FILE_RE = re.compile(r"^[\w.\-]+\.gguf$")


def validate(repo: str, filename: str) -> None:
    if not REPO_RE.match(repo):
        raise ValueError("Repo must look like  owner/name")
    if not FILE_RE.match(filename):
        raise ValueError("Filename must be a single .gguf file name (no folders)")


class DownloadWorker(QThread):
    progress = pyqtSignal(int, str)
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, repo: str, filename: str):
        super().__init__()
        self.repo, self.filename = repo, filename
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            validate(self.repo, self.filename)
            config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
            dest = config.MODELS_DIR / self.filename
            part = dest.with_suffix(dest.suffix + ".part")
            url = f"https://huggingface.co/{self.repo}/resolve/main/{self.filename}"

            have = part.stat().st_size if part.exists() else 0
            headers = {"Range": f"bytes={have}-"} if have else {}
            with requests.get(url, headers=headers, stream=True, timeout=(10, 60)) as r:
                if r.status_code == 416:  # partial file was already complete
                    self._finish(part, dest)
                    return
                r.raise_for_status()
                if have and r.status_code != 206:
                    have = 0  # server ignored Range: start over
                total = int(r.headers.get("Content-Length", 0)) + have
                got, start_got = have, have
                t0, last = time.time(), 0.0
                with open(part, "ab" if have else "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        if self._cancel:
                            self.failed.emit("Cancelled (partial file kept, it will resume next time).")
                            return
                        f.write(chunk)
                        got += len(chunk)
                        now = time.time()
                        if now - last > 0.3:
                            last = now
                            pct = int(got * 100 / total) if total else 0
                            speed = (got - start_got) / max(now - t0, 1e-6) / 1e6
                            self.progress.emit(
                                pct, f"{got / 1e9:.2f} / {total / 1e9:.2f} GB · {speed:.1f} MB/s")
            self._finish(part, dest)
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else "?"
            self.failed.emit("File not found: check the repo and filename." if code == 404
                             else f"HTTP error {code}")
        except Exception as e:
            self.failed.emit(str(e))

    def _finish(self, part, dest):
        with open(part, "rb") as f:
            magic = f.read(4)
        if magic != b"GGUF":
            part.unlink(missing_ok=True)
            self.failed.emit("Downloaded file is not a valid GGUF model (deleted).")
            return
        part.replace(dest)
        self.progress.emit(100, "Done")
        self.done.emit(str(dest))
