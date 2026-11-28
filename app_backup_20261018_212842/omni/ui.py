import re
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QKeySequence, QPalette, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSlider,
    QSpinBox, QSplitter, QTextBrowser, QVBoxLayout, QWidget,
)

from . import config, downloader, prompt, store
from .downloader import DownloadWorker
from .server import ServerManager
from .workers import ChatWorker

STYLE = """
* { font-family: "Inter", "Noto Sans", sans-serif; font-size: 13px; }
QMainWindow, QWidget#root, QDialog { background: #0f0f0f; }
QWidget { color: #e8e8e8; }
QTextBrowser, QPlainTextEdit { background: #161616; border: 1px solid #2a2a2a;
    border-radius: 10px; padding: 10px; selection-background-color: #444; }
QComboBox, QSpinBox, QLineEdit { background: #161616; border: 1px solid #2a2a2a; border-radius: 8px; padding: 6px 10px; }
QComboBox QAbstractItemView { background: #161616; selection-background-color: #333; }
QPushButton { background: #1e1e1e; border: 1px solid #333; border-radius: 8px; padding: 7px 14px; }
QPushButton:hover { background: #2a2a2a; }
QPushButton:disabled { color: #666; border-color: #222; }
QPushButton#primary { background: #f0f0f0; color: #0f0f0f; border: none; font-weight: 600; }
QPushButton#primary:hover { background: #ffffff; }
QPushButton#primary:disabled { background: #333; color: #777; }
QSlider::groove:horizontal { height: 4px; background: #333; border-radius: 2px; }
QSlider::handle:horizontal { background: #f0f0f0; width: 14px; margin: -5px 0; border-radius: 7px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #555; border-radius: 4px; background: #161616; }
QCheckBox::indicator:checked { background: #f0f0f0; }
QLabel#muted { color: #888; }
QListWidget { background: #121212; border: 1px solid #2a2a2a; border-radius: 10px; padding: 4px; outline: 0; }
QListWidget::item { padding: 8px 10px; border-radius: 6px; }
QListWidget::item:hover { background: #1c1c1c; }
QListWidget::item:selected { background: #2a2a2a; color: #ffffff; }
QProgressBar { background: #161616; border: 1px solid #2a2a2a; border-radius: 6px; text-align: center; height: 14px; }
QProgressBar::chunk { background: #f0f0f0; border-radius: 5px; }
QSplitter::handle { background: #0f0f0f; }
"""

DOT = {"OFFLINE": "#666", "LOADING": "#d9a441", "READY": "#58c27d",
       "GENERATING": "#e8e8e8", "ERROR": "#d9534f"}


class InputBox(QPlainTextEdit):
    submit = pyqtSignal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            e.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submit.emit()
            return
        super().keyPressEvent(e)


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(540)
        form = QFormLayout(self)
        self.system = QPlainTextEdit(cfg.get("system_prompt", ""))
        self.system.setPlaceholderText(
            "Leave empty for the default Omni persona. The current date/time is always added.")
        self.system.setFixedHeight(130)
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(64, 32768)
        self.max_tokens.setSingleStep(128)
        self.max_tokens.setValue(int(cfg.get("max_tokens", 1024)))
        self.auto_load = QCheckBox("Load the last used model on startup")
        self.auto_load.setChecked(bool(cfg.get("auto_load", False)))
        form.addRow("System prompt", self.system)
        form.addRow("Max reply tokens", self.max_tokens)
        form.addRow("", self.auto_load)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def values(self) -> dict:
        return {"system_prompt": self.system.toPlainText().strip(),
                "max_tokens": self.max_tokens.value(),
                "auto_load": self.auto_load.isChecked()}


class DownloadDialog(QDialog):
    downloaded = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Download a model from Hugging Face")
        self.setMinimumWidth(560)
        self.worker: DownloadWorker | None = None
        form = QFormLayout(self)
        self.repo = QLineEdit()
        self.repo.setPlaceholderText("bartowski/Llama-3.2-3B-Instruct-GGUF")
        self.file = QLineEdit()
        self.file.setPlaceholderText("Llama-3.2-3B-Instruct-Q4_K_M.gguf")
        self.bar = QProgressBar()
        self.info = QLabel("Saved into ~/Omni_AI_Agent/engine/models", objectName="muted")
        self.info.setWordWrap(True)
        self.btn_start = QPushButton("Download")
        self.btn_start.setObjectName("primary")
        self.btn_start.clicked.connect(self.start)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.btn_close)
        row.addWidget(self.btn_start)
        form.addRow("Repository", self.repo)
        form.addRow("File name", self.file)
        form.addRow(self.bar)
        form.addRow(self.info)
        form.addRow(row)

    def start(self):
        repo, fn = self.repo.text().strip(), self.file.text().strip()
        try:
            downloader.validate(repo, fn)
        except ValueError as e:
            self.info.setText(str(e))
            return
        self.bar.setValue(0)
        w = DownloadWorker(repo, fn)
        w.progress.connect(self._progress)
        w.done.connect(self._done)
        w.failed.connect(self.info.setText)
        w.finished.connect(lambda: self.btn_start.setEnabled(True))
        self.worker = w
        self.btn_start.setEnabled(False)
        w.start()

    def _progress(self, pct, text):
        self.bar.setValue(pct)
        self.info.setText(text)

    def _done(self, path):
        self.info.setText(f"Saved: {path}")
        self.downloaded.emit(path)

    def reject(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(5000)
        super().reject()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Omni AI Desktop")
        self.resize(1180, 760)
        self.cfg = config.load()
        self.state = "OFFLINE"
        self.chat_data = store.new_chat()
        self.files: list[str] = []
        self.worker: ChatWorker | None = None
        self._threads: set = set()
        self._partial = ""
        self._sources: list = []
        self._stats = ""
        self._error = ""
        self._regen_backup = None
        self._last_download = ""

        self._render_timer = QTimer(self)
        self._render_timer.setInterval(120)
        self._render_timer.timeout.connect(self.render)

        self.server = ServerManager(self)
        self.server.loading.connect(lambda: self.set_state("LOADING", "Loading model…"))
        self.server.ready.connect(lambda: self.set_state("READY", self._ready_msg()))
        self.server.stopped.connect(lambda: self.set_state("OFFLINE", "No model loaded"))
        self.server.error.connect(self.on_server_error)

        self._build()
        self.refresh_models()
        self.refresh_chat_list()
        self.set_state("OFFLINE", "No model loaded")
        self.render(live=False)

        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new_chat)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=lambda: self.input.setFocus())
        QTimer.singleShot(400, self.maybe_autoload)

    @property
    def msgs(self) -> list:
        return self.chat_data["messages"]

    # ---------- layout ----------
    def _build(self):
        self.setStyleSheet(STYLE)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.setCentralWidget(split)

        # --- sidebar ---
        side = QWidget(objectName="root")
        side.setMinimumWidth(190)
        side.setMaximumWidth(340)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 14, 0, 14)
        sv.setSpacing(8)
        sv.addWidget(QLabel("Chats  (double-click to rename)", objectName="muted"))
        self.chat_list = QListWidget()
        self.chat_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chat_list.itemClicked.connect(self.on_chat_selected)
        self.chat_list.itemDoubleClicked.connect(self.on_rename)
        sv.addWidget(self.chat_list, 1)
        self.btn_new = QPushButton("＋ New chat")
        self.btn_new.setObjectName("primary")
        self.btn_new.clicked.connect(self.new_chat)
        self.btn_del = QPushButton("Delete chat")
        self.btn_del.clicked.connect(self.on_delete)
        sv.addWidget(self.btn_new)
        sv.addWidget(self.btn_del)
        split.addWidget(side)

        # --- main panel ---
        root = QWidget(objectName="root")
        v = QVBoxLayout(root)
        v.setContentsMargins(10, 14, 16, 14)
        v.setSpacing(10)

        row1 = QHBoxLayout()
        self.dot = QLabel("●")
        self.status_label = QLabel("")
        row1.addWidget(self.dot)
        row1.addWidget(self.status_label, 1)
        v.addLayout(row1)

        row2 = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.setMinimumWidth(260)
        self.btn_refresh = QPushButton("↻")
        self.btn_refresh.setFixedWidth(40)
        self.btn_refresh.setToolTip("Rescan the models folder")
        self.btn_refresh.clicked.connect(self.refresh_models)
        self.btn_load = QPushButton("Load model")
        self.btn_load.setObjectName("primary")
        self.btn_load.clicked.connect(self.on_load_clicked)
        self.spin_ngl = QSpinBox()
        self.spin_ngl.setRange(0, 999)
        self.spin_ngl.setValue(self.cfg["ngl"])
        self.spin_ngl.setPrefix("GPU layers ")
        self.spin_ctx = QSpinBox()
        self.spin_ctx.setRange(512, 131072)
        self.spin_ctx.setSingleStep(512)
        self.spin_ctx.setValue(self.cfg["ctx"])
        self.spin_ctx.setPrefix("ctx ")
        row2.addWidget(self.combo, 1)
        for w in (self.btn_refresh, self.spin_ngl, self.spin_ctx, self.btn_load):
            row2.addWidget(w)
        v.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Temperature"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 200)
        self.slider.setValue(int(self.cfg["temperature"] * 100))
        self.slider.setFixedWidth(150)
        self.temp_label = QLabel("", objectName="muted")
        self.slider.valueChanged.connect(lambda x: self.temp_label.setText(f"{x/100:.2f}"))
        self.temp_label.setText(f"{self.slider.value()/100:.2f}")
        row3.addWidget(self.slider)
        row3.addWidget(self.temp_label)
        row3.addSpacing(14)
        self.web_chk = QCheckBox("Live web search")
        self.web_chk.setChecked(self.cfg["web_search"])
        row3.addWidget(self.web_chk)
        row3.addStretch(1)
        self.btn_regen = QPushButton("⟳ Regenerate")
        self.btn_regen.clicked.connect(self.on_regenerate)
        self.btn_export = QPushButton("Export")
        self.btn_export.clicked.connect(self.on_export)
        self.btn_dl = QPushButton("Get model")
        self.btn_dl.clicked.connect(self.on_download)
        self.btn_settings = QPushButton("⚙")
        self.btn_settings.setFixedWidth(40)
        self.btn_settings.setToolTip("Settings")
        self.btn_settings.clicked.connect(self.on_settings)
        for w in (self.btn_regen, self.btn_export, self.btn_dl, self.btn_settings):
            row3.addWidget(w)
        v.addLayout(row3)

        self.chat = QTextBrowser()
        self.chat.setOpenExternalLinks(True)
        self.chat.setPlaceholderText("Load a model, then start chatting.")
        pal = self.chat.palette()
        pal.setColor(QPalette.ColorRole.Link, QColor("#9ecbff"))
        self.chat.setPalette(pal)
        v.addWidget(self.chat, 1)

        self.attach_label = QLabel("", objectName="muted")
        v.addWidget(self.attach_label)

        row4 = QHBoxLayout()
        self.btn_attach = QPushButton("＋ Attach")
        self.btn_attach.clicked.connect(self.on_attach)
        self.input = InputBox()
        self.input.setPlaceholderText("Message Omni…  (Enter to send, Shift+Enter for newline)")
        self.input.setFixedHeight(76)
        self.input.submit.connect(self.on_send_clicked)
        self.btn_send = QPushButton("Send")
        self.btn_send.setObjectName("primary")
        self.btn_send.clicked.connect(self.on_send_clicked)
        row4.addWidget(self.btn_attach, 0, Qt.AlignmentFlag.AlignBottom)
        row4.addWidget(self.input, 1)
        row4.addWidget(self.btn_send, 0, Qt.AlignmentFlag.AlignBottom)
        v.addLayout(row4)

        split.addWidget(root)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([230, 950])

    # ---------- state machine ----------
    def _ready_msg(self) -> str:
        msg = f"Ready · {self.combo.currentText()}"
        return msg + (f" · {self._stats}" if self._stats else "")

    def set_state(self, state: str, msg: str = ""):
        self.state = state
        self.dot.setStyleSheet(f"color: {DOT[state]}; font-size: 16px;")
        self.status_label.setText(msg.splitlines()[0] if msg else state.title())

        idle = state in ("OFFLINE", "ERROR")
        self.combo.setEnabled(idle)
        self.btn_refresh.setEnabled(idle)
        self.spin_ngl.setEnabled(idle)
        self.spin_ctx.setEnabled(idle)
        self.btn_load.setEnabled(state != "GENERATING")
        self.btn_load.setText({"OFFLINE": "Load model", "ERROR": "Load model",
                               "LOADING": "Cancel", "READY": "Unload",
                               "GENERATING": "Unload"}[state])
        self.input.setEnabled(state in ("READY", "GENERATING"))
        self.btn_attach.setEnabled(state == "READY")
        self.btn_send.setEnabled(state in ("READY", "GENERATING"))
        self.btn_send.setText("Stop" if state == "GENERATING" else "Send")
        self._sync_buttons()
        if state == "READY":
            self.input.setFocus()

    def _sync_buttons(self):
        gen = self.state == "GENERATING"
        self.chat_list.setEnabled(not gen)
        self.btn_new.setEnabled(not gen)
        self.btn_del.setEnabled(not gen and self.chat_list.currentItem() is not None)
        self.btn_regen.setEnabled(self.state == "READY" and len(self.msgs) >= 2
                                  and self.msgs[-1]["role"] == "assistant")
        self.btn_export.setEnabled(bool(self.msgs))

    def on_server_error(self, msg: str):
        self.set_state("ERROR", msg)
        self._error = msg
        self.render(live=False)

    # ---------- rendering (markdown) ----------
    def transcript_md(self, live: bool = False, with_error: bool = True) -> str:
        blocks = []
        for m in self.msgs:
            if m["role"] == "user":
                blocks.append("**You**\n\n" + m["content"].replace("\n", "  \n"))
            else:
                b = "**Omni**\n\n" + m["content"]
                src = m.get("sources")
                if src:
                    links = []
                    for i, s in enumerate(src, 1):
                        title = (s.get("title") or s.get("url", "")).replace("[", "(").replace("]", ")")
                        url = s.get("url", "").replace(" ", "%20").replace(")", "%29")
                        links.append(f"{i}. [{title}]({url})")
                    b += "\n\n*Sources*\n\n" + "\n".join(links)
                blocks.append(b)
        if live:
            blocks.append("**Omni**\n\n" + self._partial + "▌")
        if with_error and self._error:
            blocks.append("**Error**\n\n" + self._error)
        return "\n\n---\n\n".join(blocks)

    def render(self, live=None):
        if live is None:
            live = self.state == "GENERATING"
        sb = self.chat.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 24
        prev = sb.value()
        self.chat.setMarkdown(self.transcript_md(live))
        sb.setValue(sb.maximum() if at_bottom else prev)

    # ---------- models ----------
    def refresh_models(self):
        self.combo.clear()
        models = config.list_models()
        for m in models:
            self.combo.addItem(m.name, str(m))
        if not models:
            self.combo.addItem("No .gguf files in engine/models", "")
        idx = self.combo.findData(self.cfg.get("last_model", ""))
        if idx >= 0:
            self.combo.setCurrentIndex(idx)

    def on_load_clicked(self):
        if self.state in ("LOADING", "READY"):
            self.server.stop()
            return
        path = self.combo.currentData()
        if not path:
            QMessageBox.information(self, "No model",
                                    f"Put a .gguf file in:\n{config.MODELS_DIR}\n\nor use “Get model”.")
            return
        self.cfg["last_model"] = path
        self._stats = ""
        self._error = ""
        self.server.start(path, self.spin_ngl.value(), self.spin_ctx.value())

    def maybe_autoload(self):
        p = self.cfg.get("last_model", "")
        if self.cfg.get("auto_load") and p and Path(p).exists() and self.state == "OFFLINE":
            idx = self.combo.findData(p)
            if idx >= 0:
                self.combo.setCurrentIndex(idx)
                self.on_load_clicked()

    def on_download(self):
        dlg = DownloadDialog(self)
        dlg.downloaded.connect(lambda p: setattr(self, "_last_download", p))
        dlg.exec()
        if self._last_download and self.state in ("OFFLINE", "ERROR"):
            self.cfg["last_model"] = self._last_download
            self.refresh_models()
        self._last_download = ""

    def on_settings(self):
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec():
            self.cfg.update(dlg.values())
            config.save(self.cfg)

    # ---------- chats (history) ----------
    def refresh_chat_list(self):
        self.chat_list.blockSignals(True)
        self.chat_list.clear()
        for c in store.list_chats():
            it = QListWidgetItem(c["title"])
            it.setData(Qt.ItemDataRole.UserRole, c["id"])
            it.setToolTip(c["title"])
            self.chat_list.addItem(it)
            if c["id"] == self.chat_data["id"]:
                self.chat_list.setCurrentItem(it)
        self.chat_list.blockSignals(False)
        self._sync_buttons()

    def on_chat_selected(self, item):
        cid = item.data(Qt.ItemDataRole.UserRole)
        if cid == self.chat_data["id"]:
            return
        if self.state == "GENERATING":
            self.refresh_chat_list()
            return
        data = store.load_chat(cid)
        if data is None:
            QMessageBox.warning(self, "Chat", "Could not read this chat file.")
            self.refresh_chat_list()
            return
        self.chat_data = data
        self._error = ""
        self.render(live=False)
        self._sync_buttons()

    def new_chat(self):
        if self.state == "GENERATING":
            return
        self.chat_data = store.new_chat()
        self._error = ""
        self.refresh_chat_list()
        self.render(live=False)
        self.input.setFocus()

    def on_rename(self, item):
        if self.state == "GENERATING":
            return
        cid = item.data(Qt.ItemDataRole.UserRole)
        title, ok = QInputDialog.getText(self, "Rename chat", "Title:", text=item.text())
        title = title.strip()[:80]
        if not ok or not title:
            return
        data = self.chat_data if cid == self.chat_data["id"] else store.load_chat(cid)
        if data is None:
            return
        data["title"] = title
        store.save_chat(data, touch=False)
        self.refresh_chat_list()

    def on_delete(self):
        item = self.chat_list.currentItem()
        if not item or self.state == "GENERATING":
            return
        cid = item.data(Qt.ItemDataRole.UserRole)
        if QMessageBox.question(
            self, "Delete chat", f"Delete “{item.text()}”? This cannot be undone."
        ) != QMessageBox.StandardButton.Yes:
            return
        store.delete_chat(cid)
        if cid == self.chat_data["id"]:
            self.chat_data = store.new_chat()
            self._error = ""
        self.refresh_chat_list()
        self.render(live=False)

    def on_export(self):
        if not self.msgs:
            return
        safe = re.sub(r"[^\w\- ]+", "", self.chat_data["title"]).strip().replace(" ", "_") or "chat"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export chat", str(Path.home() / f"{safe}.md"), "Markdown (*.md)")
        if not path:
            return
        try:
            Path(path).write_text(
                f"# {self.chat_data['title']}\n\n" + self.transcript_md(False, with_error=False) + "\n",
                encoding="utf-8")
        except OSError as e:
            QMessageBox.warning(self, "Export failed", str(e))

    # ---------- attachments ----------
    def on_attach(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach text/code files", str(Path.home()))
        for p in paths:
            try:
                prompt.read_text_file(p)  # validate now
                if p not in self.files:
                    self.files.append(p)
            except Exception as e:
                QMessageBox.warning(self, "Cannot attach", str(e))
        self.update_attach_label()

    def update_attach_label(self):
        self.attach_label.setText(
            "Attached (next message): " + ", ".join(Path(f).name for f in self.files) if self.files else ""
        )

    # ---------- generation ----------
    def on_send_clicked(self):
        if self.state == "GENERATING":
            if self.worker:
                self.worker.abort()
            return
        text = self.input.toPlainText().strip()
        if not text or self.state != "READY":
            return
        self.input.clear()
        files = list(self.files)
        self.files.clear()
        self.update_attach_label()
        self._regen_backup = None
        self._begin(text, files)

    def on_regenerate(self):
        if not (self.state == "READY" and len(self.msgs) >= 2 and self.msgs[-1]["role"] == "assistant"):
            return
        assistant = self.msgs.pop()
        user = self.msgs.pop()
        self._regen_backup = (user, assistant)
        self._begin(user["content"], [])

    def _begin(self, text: str, files: list):
        self._error = ""
        self._partial = ""
        self._sources = []
        self._stats = ""
        history = list(self.msgs)
        self.msgs.append({"role": "user", "content": text})
        if self.chat_data["title"] == "New chat":
            self.chat_data["title"] = re.sub(r"\s+", " ", text).strip()[:48] or "New chat"
        self.set_state("GENERATING", "Generating…")

        w = ChatWorker(history, text, self.slider.value() / 100, self.web_chk.isChecked(),
                       files, int(self.cfg.get("max_tokens", 1024)), self.cfg.get("system_prompt", ""))
        w.status.connect(self.status_label.setText)
        w.token.connect(self.on_token)
        w.sources.connect(lambda s: setattr(self, "_sources", s))
        w.stats.connect(lambda s: setattr(self, "_stats", s))
        w.finished_ok.connect(self.on_done)
        w.failed.connect(self.on_fail)
        self._threads.add(w)
        w.finished.connect(lambda w=w: self._threads.discard(w))
        self.worker = w
        self._render_timer.start()
        self.render(live=True)
        w.start()

    def on_token(self, tok: str):
        self._partial += tok  # the render timer redraws (throttled)

    def _undo_pending_user(self):
        """Generation produced nothing: roll back so history stays consistent."""
        if self.msgs and self.msgs[-1]["role"] == "user":
            text = self.msgs.pop()["content"]
            if self._regen_backup:
                self.msgs.extend(self._regen_backup)
            else:
                self.input.setPlainText(text)
        if not self.msgs:
            self.chat_data["title"] = "New chat"
        self._regen_backup = None

    def _after_generation(self):
        self._partial = ""
        self.render(live=False)
        if self.server.is_running():
            self.set_state("READY", self._ready_msg())
        else:
            self.set_state("ERROR", "Server stopped")

    def on_done(self, reply: str):
        self._render_timer.stop()
        if reply.strip():
            msg = {"role": "assistant", "content": reply}
            if self._sources:
                msg["sources"] = self._sources
            self.msgs.append(msg)
            self._regen_backup = None
            store.save_chat(self.chat_data)
            self.refresh_chat_list()
        else:
            self._undo_pending_user()
        self._after_generation()

    def on_fail(self, msg: str):
        self._render_timer.stop()
        self._undo_pending_user()
        self._error = msg
        self._after_generation()

    # ---------- shutdown ----------
    def closeEvent(self, e):
        self.cfg.update(temperature=self.slider.value() / 100, web_search=self.web_chk.isChecked(),
                        ngl=self.spin_ngl.value(), ctx=self.spin_ctx.value())
        config.save(self.cfg)
        self._render_timer.stop()
        for w in list(self._threads):
            w.abort()
            w.wait(2000)
        self.server.stop()  # kills llama-server -> GPU memory released
        e.accept()
