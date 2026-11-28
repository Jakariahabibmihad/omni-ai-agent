import html
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QTextBrowser,
    QVBoxLayout, QWidget,
)

from . import config, prompt
from .server import ServerManager
from .workers import ChatWorker

STYLE = """
* { font-family: "Inter", "Noto Sans", sans-serif; font-size: 13px; }
QMainWindow, QWidget#root { background: #0f0f0f; }
QWidget { color: #e8e8e8; }
QTextBrowser, QPlainTextEdit { background: #161616; border: 1px solid #2a2a2a;
    border-radius: 10px; padding: 10px; selection-background-color: #444; }
QComboBox, QSpinBox { background: #161616; border: 1px solid #2a2a2a; border-radius: 8px; padding: 6px 10px; }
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


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Omni AI Desktop")
        self.resize(980, 720)
        self.cfg = config.load()
        self.state = "OFFLINE"
        self.history: list[dict] = []
        self.files: list[str] = []
        self.worker: ChatWorker | None = None
        self._threads: set = set()

        self.server = ServerManager(self)
        self.server.loading.connect(lambda: self.set_state("LOADING", "Loading model…"))
        self.server.ready.connect(lambda: self.set_state("READY", f"Ready · {self.combo.currentText()}"))
        self.server.stopped.connect(lambda: self.set_state("OFFLINE", "No model loaded"))
        self.server.error.connect(self.on_server_error)

        self._build()
        self.refresh_models()
        self.set_state("OFFLINE", "No model loaded")

    # ---------- layout ----------
    def _build(self):
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        self.setStyleSheet(STYLE)
        v = QVBoxLayout(root)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        # status row
        row1 = QHBoxLayout()
        self.dot = QLabel("●")
        self.status_label = QLabel("")
        row1.addWidget(self.dot)
        row1.addWidget(self.status_label, 1)
        v.addLayout(row1)

        # model row
        row2 = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.setMinimumWidth(320)
        self.btn_refresh = QPushButton("↻")
        self.btn_refresh.setFixedWidth(40)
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

        # options row
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Temperature"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 200)
        self.slider.setValue(int(self.cfg["temperature"] * 100))
        self.slider.setFixedWidth(180)
        self.temp_label = QLabel("", objectName="muted")
        self.slider.valueChanged.connect(lambda x: self.temp_label.setText(f"{x/100:.2f}"))
        self.temp_label.setText(f"{self.slider.value()/100:.2f}")
        row3.addWidget(self.slider)
        row3.addWidget(self.temp_label)
        row3.addSpacing(20)
        self.web_chk = QCheckBox("Live web search")
        self.web_chk.setChecked(self.cfg["web_search"])
        row3.addWidget(self.web_chk)
        row3.addStretch(1)
        self.btn_clear = QPushButton("New chat")
        self.btn_clear.clicked.connect(self.new_chat)
        row3.addWidget(self.btn_clear)
        v.addLayout(row3)

        # chat
        self.chat = QTextBrowser()
        self.chat.setOpenExternalLinks(True)
        v.addWidget(self.chat, 1)

        # attachments label
        self.attach_label = QLabel("", objectName="muted")
        v.addWidget(self.attach_label)

        # input row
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

    # ---------- state machine ----------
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
        if state == "READY":
            self.input.setFocus()

    def on_server_error(self, msg: str):
        self.set_state("ERROR", msg)
        self.chat.append(f'<p style="color:#d9534f"><b>Error</b><br>{html.escape(msg).replace(chr(10), "<br>")}</p>')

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
            QMessageBox.information(self, "No model", f"Put a .gguf file in:\n{config.MODELS_DIR}")
            return
        self.cfg["last_model"] = path
        self.server.start(path, self.spin_ngl.value(), self.spin_ctx.value())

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

    # ---------- chat ----------
    def new_chat(self):
        if self.state == "GENERATING":
            return
        self.history.clear()
        self.chat.clear()

    def on_send_clicked(self):
        if self.state == "GENERATING":
            if self.worker:
                self.worker.abort()
            return
        text = self.input.toPlainText().strip()
        if not text or self.state != "READY":
            return
        self.input.clear()
        self.chat.append(f'<p><b>You</b><br>{html.escape(text).replace(chr(10), "<br>")}</p>')
        self.chat.append('<p><b>Omni</b></p>')
        self.chat.append("")
        self.set_state("GENERATING", "Generating…")

        w = ChatWorker(list(self.history), text, self.slider.value() / 100,
                       self.web_chk.isChecked(), list(self.files))
        w.status.connect(self.status_label.setText)
        w.token.connect(self.on_token)
        w.finished_ok.connect(lambda reply, t=text: self.on_done(t, reply))
        w.failed.connect(self.on_fail)
        self._threads.add(w)
        w.finished.connect(lambda w=w: self._threads.discard(w))
        self.worker = w
        self.files.clear()
        self.update_attach_label()
        w.start()

    def on_token(self, tok: str):
        self.chat.moveCursor(QTextCursor.MoveOperation.End)
        self.chat.insertPlainText(tok)
        self.chat.verticalScrollBar().setValue(self.chat.verticalScrollBar().maximum())

    def on_done(self, user_text: str, reply: str):
        if reply:
            self.history += [{"role": "user", "content": user_text},
                             {"role": "assistant", "content": reply}]
        self.chat.append("")
        if self.server.is_running():
            self.set_state("READY", f"Ready · {self.combo.currentText()}")

    def on_fail(self, msg: str):
        self.chat.append(f'<p style="color:#d9534f"><b>Error</b> {html.escape(msg)}</p>')
        if self.server.is_running():
            self.set_state("READY", f"Ready · {self.combo.currentText()}")
        else:
            self.set_state("ERROR", msg)

    # ---------- shutdown ----------
    def closeEvent(self, e):
        self.cfg.update(temperature=self.slider.value() / 100, web_search=self.web_chk.isChecked(),
                        ngl=self.spin_ngl.value(), ctx=self.spin_ctx.value())
        config.save(self.cfg)
        for w in list(self._threads):
            w.abort()
            w.wait(2000)
        self.server.stop()  # kills llama-server -> GPU memory released
        e.accept()
