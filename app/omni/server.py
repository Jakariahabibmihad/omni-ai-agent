from PyQt6.QtCore import QObject, QProcess, pyqtSignal

from . import config
from .workers import HealthWorker


class ServerManager(QObject):
    loading = pyqtSignal()
    ready = pyqtSignal()
    stopped = pyqtSignal()
    error = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: QProcess | None = None
        self.health: HealthWorker | None = None
        self._expected_stop = False
        self._log: list[str] = []

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning

    def start(self, model_path: str, ngl: int, ctx: int):
        self.stop()
        if not config.SERVER_BIN.exists():
            self.error.emit(f"llama-server not found at {config.SERVER_BIN}. Build it first (Step 1).")
            return
        self._log.clear()
        self._expected_stop = False

        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyReadStandardOutput.connect(self._on_output)
        p.finished.connect(self._on_finished)
        p.errorOccurred.connect(self._on_proc_error)
        p.start(str(config.SERVER_BIN), [
            "-m", model_path,
            "--host", config.HOST,
            "--port", str(config.PORT),
            "-ngl", str(ngl),
            "-c", str(ctx),
        ])
        self.proc = p
        self.loading.emit()

        h = HealthWorker()
        h.ready.connect(self.ready)
        h.failed.connect(self.error)
        h.start()
        self.health = h

    def stop(self):
        """Graceful SIGTERM, then SIGKILL. Process exit frees all VRAM."""
        if self.health:
            self.health.stop()
            self.health.wait(1500)
            self.health = None
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            self._expected_stop = True
            self.proc.terminate()
            if not self.proc.waitForFinished(5000):
                self.proc.kill()
                self.proc.waitForFinished(2000)
        self.proc = None

    # --- internals ---
    def _on_output(self):
        if not self.proc:
            return
        text = bytes(self.proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._log.extend(text.splitlines())
        self._log = self._log[-40:]

    def _on_finished(self, code, _status):
        if self.health:
            self.health.stop()
        if self._expected_stop:
            self.stopped.emit()
        else:
            tail = "\n".join(self._log[-8:])
            self.error.emit(f"llama-server exited unexpectedly (code {code}).\n{tail}")

    def _on_proc_error(self, err):
        if not self._expected_stop:
            self.error.emit(f"Could not run llama-server ({err.name}).")
