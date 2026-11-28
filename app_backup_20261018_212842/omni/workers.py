import json
import time

import requests
from PyQt6.QtCore import QThread, pyqtSignal

from . import config, prompt


class HealthWorker(QThread):
    """Polls /health until llama-server has finished loading the model."""
    ready = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, timeout: int = 240):
        super().__init__()
        self.timeout = timeout
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        t0 = time.time()
        while not self._stop and time.time() - t0 < self.timeout:
            try:
                if requests.get(f"{config.BASE_URL}/health", timeout=2).status_code == 200:
                    self.ready.emit()
                    return
            except requests.RequestException:
                pass
            self.msleep(500)
        if not self._stop:
            self.failed.emit("Timed out waiting for the model to load.")


class ChatWorker(QThread):
    status = pyqtSignal(str)
    token = pyqtSignal(str)
    sources = pyqtSignal(list)
    stats = pyqtSignal(str)
    finished_ok = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, history, user_text, temperature, use_web, files,
                 max_tokens=1024, system_text=""):
        super().__init__()
        self.history, self.user_text = history, user_text
        self.temperature, self.use_web, self.files = temperature, use_web, files
        self.max_tokens = max_tokens
        self.system_text = system_text
        self._abort = False

    def abort(self):
        self._abort = True

    def run(self):
        full = []
        try:
            messages, srcs = prompt.build_messages(
                self.history, self.user_text, self.use_web, self.files,
                self.status.emit, self.system_text,
            )
            if srcs:
                self.sources.emit(srcs)
            if self._abort:
                self.finished_ok.emit("")
                return
            self.status.emit("Generating…")
            payload = {
                "messages": messages,
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
                "stream": True,
            }
            n, t_first = 0, None
            with requests.post(
                f"{config.BASE_URL}/v1/chat/completions",
                json=payload, stream=True, timeout=(5, 600),
            ) as r:
                r.raise_for_status()
                r.encoding = "utf-8"
                for line in r.iter_lines(chunk_size=1, decode_unicode=True):  # chunk_size=1: no read-ahead buffering
                    if self._abort:
                        break
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    choices = json.loads(data).get("choices") or [{}]
                    delta = choices[0].get("delta", {}).get("content")
                    if delta:
                        if t_first is None:
                            t_first = time.time()
                        n += 1
                        full.append(delta)
                        self.token.emit(delta)
            if n > 1 and t_first:
                dt = time.time() - t_first
                if dt > 0:
                    self.stats.emit(f"~{n / dt:.1f} tok/s")
            self.finished_ok.emit("".join(full))
        except requests.ConnectionError:
            self.failed.emit("Cannot reach llama-server. Is a model loaded?")
        except Exception as e:
            self.failed.emit(str(e))
