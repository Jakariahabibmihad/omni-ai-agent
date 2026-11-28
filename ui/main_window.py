import os
import sys
import json
import time
import datetime
import subprocess
import requests

try:
    from duckduckgo_search import DDGS
except ImportError:
    pass

from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QTextEdit, 
    QLineEdit, QPushButton, QLabel, QComboBox, QFileDialog, QMessageBox,
    QSlider, QFrame, QCheckBox
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal

# ==========================================
# 1. STORAGE & PLUGINS MANAGERS
# ==========================================
class StorageManager:
    SETTINGS_PATH = os.path.expanduser("~/Omni_AI_Agent/settings.json")
    HISTORY_PATH = os.path.expanduser("~/Omni_AI_Agent/chat_history.json")

    @staticmethod
    def save_settings(data):
        try:
            with open(StorageManager.SETTINGS_PATH, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4)
        except Exception:
            pass

    @staticmethod
    def load_settings():
        if os.path.exists(StorageManager.SETTINGS_PATH):
            try:
                with open(StorageManager.SETTINGS_PATH, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    @staticmethod
    def read_file(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return f.read()
        except Exception as e:
            return f"[Error reading file]: {str(e)}"

# ==========================================
# 2. BACKGROUND WORKERS
# ==========================================
class ServerChecker(QThread):
    ready_signal = pyqtSignal()
    
    def run(self):
        for _ in range(120):
            try:
                response = requests.get("http://127.0.0.1:8080/v1/models", timeout=1)
                if response.status_code == 200:
                    self.ready_signal.emit()
                    return
            except requests.exceptions.ConnectionError:
                time.sleep(1)

class AIWorker(QThread):
    finished_signal = pyqtSignal(str)
    error_signal = pyqtSignal(str)

    def __init__(self, messages, temp, use_web_search=False, raw_query=""):
        super().__init__()
        self.messages = messages
        self.temp = temp
        self.use_web_search = use_web_search
        self.raw_query = raw_query

    def run(self):
        try:
            if self.use_web_search and self.raw_query:
                try:
                    results = DDGS().text(self.raw_query, max_results=3)
                    if results:
                        search_context = "\n\n[Live Web Search Context]:\n"
                        for res in results:
                            search_context += f"- {res['body']}\n"
                        self.messages[-1]["content"] += search_context + "\nPlease answer using the provided web search context if relevant."
                except Exception as e:
                    print(f"Web Search Error: {e}")

            url = "http://127.0.0.1:8080/v1/chat/completions"
            payload = {"messages": self.messages, "temperature": self.temp, "stream": False}
            
            response = requests.post(url, json=payload, timeout=120)
            if response.status_code == 200:
                self.finished_signal.emit(response.json()["choices"][0]["message"]["content"])
            else:
                self.error_signal.emit(f"Server Error: {response.text}")
                
        except Exception as e:
            self.error_signal.emit(str(e))

# ==========================================
# 3. MAIN UI APP
# ==========================================
class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.server_process = None
        self.checker_thread = None
        self.attached_file_content = ""
        
        os.makedirs(os.path.expanduser("~/Omni_AI_Agent/plugins"), exist_ok=True)
        os.makedirs(os.path.expanduser("~/Omni_AI_Agent/engine/models"), exist_ok=True)

        self.initUI()
        self.load_user_settings()

    def initUI(self):
        self.setWindowTitle('Omni AI Assistant - Ultimate Full Feature')
        self.setGeometry(100, 100, 1250, 800)
        self.setStyleSheet("""
            QWidget { background-color: #ffffff; color: #111111; font-family: 'Segoe UI', Arial, sans-serif; }
            QTextEdit { background-color: #f9f9f9; border: 1px solid #dddddd; padding: 10px; font-size: 14px; border-radius: 8px;}
            QLineEdit, QComboBox { background-color: #ffffff; border: 1px solid #cccccc; padding: 8px; border-radius: 6px; }
            QPushButton { background-color: #f1f1f1; border: 1px solid #cccccc; padding: 8px 12px; border-radius: 6px; font-weight: bold; }
            QPushButton:hover { background-color: #e5e5e5; }
            QPushButton:disabled { background-color: #e0e0e0; color: #999999; }
        """)

        main_layout = QHBoxLayout(self)

        # --- Sidebar ---
        sidebar_layout = QVBoxLayout()
        sidebar_layout.setSpacing(14)
        title_label = QLabel("OMNI AI AGENT")
        title_label.setStyleSheet("color: #000000; font-size: 18px; font-weight: bold;")
        sidebar_layout.addWidget(title_label)

        self.load_model_btn = QPushButton("📂 Load Local Model (.gguf)")
        self.load_model_btn.clicked.connect(self.load_local_model)
        sidebar_layout.addWidget(self.load_model_btn)
        
        self.model_status = QLabel("Status: Ready to load model")
        self.model_status.setStyleSheet("color: #777777; font-size: 12px;")
        sidebar_layout.addWidget(self.model_status)

        self.web_search_chk = QCheckBox("Enable Live Web Search (RAG)")
        sidebar_layout.addWidget(self.web_search_chk)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: #e0e0e0;")
        sidebar_layout.addWidget(sep)

        sidebar_layout.addWidget(QLabel("HISTORY & LOGS"))
        self.history_display = QTextEdit()
        self.history_display.setReadOnly(True)
        sidebar_layout.addWidget(self.history_display)
        
        self.new_chat_btn = QPushButton("New Chat")
        self.new_chat_btn.clicked.connect(lambda: self.chat_display.clear())
        sidebar_layout.addWidget(self.new_chat_btn)
        main_layout.addLayout(sidebar_layout, 1)

        # --- Main Chat Area ---
        right_layout = QVBoxLayout()
        right_layout.setSpacing(14)
        
        top_toolbar = QHBoxLayout()
        top_toolbar.addWidget(QLabel("Temp:"))
        self.temp_slider = QSlider(Qt.Orientation.Horizontal)
        self.temp_slider.setRange(1, 10)
        self.temp_slider.setValue(7)
        top_toolbar.addWidget(self.temp_slider)
        
        self.file_btn = QPushButton("📁 Read File")
        self.file_btn.clicked.connect(self.attach_file)
        top_toolbar.addWidget(self.file_btn)
        right_layout.addLayout(top_toolbar)

        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        right_layout.addWidget(self.chat_display)

        bottom_layout = QHBoxLayout()
        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Type your prompt here...")
        self.input_box.returnPressed.connect(self.send_message)
        self.input_box.setEnabled(False)
        bottom_layout.addWidget(self.input_box)
        
        self.send_btn = QPushButton("Send")
        self.send_btn.clicked.connect(self.send_message)
        self.send_btn.setEnabled(False)
        bottom_layout.addWidget(self.send_btn)

        right_layout.addLayout(bottom_layout, 3)
        main_layout.addLayout(right_layout, 3)

    def load_user_settings(self):
        settings = StorageManager.load_settings()
        if "temperature" in settings:
            self.temp_slider.setValue(settings["temperature"])

    def save_user_settings(self):
        settings = {"temperature": self.temp_slider.value()}
        StorageManager.save_settings(settings)

    def attach_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Open Local File")
        if file_path:
            content = StorageManager.read_file(file_path)
            self.attached_file_content = f"\n\n[Context from {os.path.basename(file_path)}]:\n{content}"
            self.chat_display.append(f"<b>[System]:</b> Attached file context: {os.path.basename(file_path)}")

    def load_local_model(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Select Local GGUF Model File", 
            os.path.expanduser("~/Omni_AI_Agent/engine/models"), "GGUF Files (*.gguf)"
        )
        if file_path:
            self.stop_local_server()
            
            bin_dir = os.path.expanduser("~/Omni_AI_Agent/engine/llama.cpp/build/bin")
            server_bin = os.path.join(bin_dir, "llama-server")
            
            cmd = [server_bin, "-m", file_path, "-ngl", "33", "-c", "4096", "--host", "127.0.0.1", "--port", "8080"]
            
            try:
                self.chat_display.append(f"<b>[System]:</b> Starting background AI server. Please wait...")
                self.model_status.setText(f"Loaded: {os.path.basename(file_path)}")
                
                self.input_box.setEnabled(False)
                self.send_btn.setEnabled(False)
                self.load_model_btn.setEnabled(False)
                QApplication.processEvents()

                self.server_process = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=bin_dir)
                
                self.checker_thread = ServerChecker()
                self.checker_thread.ready_signal.connect(self.on_server_ready)
                self.checker_thread.start()
                
            except Exception as e:
                self.chat_display.append(f"<b>[Error]:</b> {str(e)}")
                self.load_model_btn.setEnabled(True)

    def on_server_ready(self):
        self.chat_display.append("<b>[System]:</b> Model loaded into GPU successfully! Ready to chat.")
        self.input_box.setEnabled(True)
        self.send_btn.setEnabled(True)
        self.load_model_btn.setEnabled(True)

    def stop_local_server(self):
        if self.server_process:
            self.server_process.terminate()
            try:
                self.server_process.wait(timeout=2)
            except:
                self.server_process.kill()
            self.server_process = None

    def closeEvent(self, event):
        self.save_user_settings()
        self.stop_local_server()
        event.accept()

    def send_message(self):
        user_text = self.input_box.text().strip()
        if not user_text: return
        
        self.chat_display.append(f"<b>[You]:</b> {user_text}")
        self.input_box.clear()
        self.send_btn.setEnabled(False)
        
        current_time = datetime.datetime.now().strftime("%A, %d %B %Y, %I:%M %p")
        enhanced_prompt = f"[System Note: Time is {current_time}]\n\n{user_text}{self.attached_file_content}"
        self.attached_file_content = ""
        
        messages = [{"role": "user", "content": enhanced_prompt}]
        temp = self.temp_slider.value() / 10.0
        
        self.worker = AIWorker(messages, temp, use_web_search=self.web_search_chk.isChecked(), raw_query=user_text)
        self.worker.finished_signal.connect(self.handle_ai_reply)
        self.worker.error_signal.connect(self.handle_ai_error)
        self.worker.start()

    def handle_ai_reply(self, reply):
        self.chat_display.append(f"<b>[Omni AI]:</b> {reply}")
        self.send_btn.setEnabled(True)

    def handle_ai_error(self, error):
        self.chat_display.append(f"<b>[Error]:</b> {error}")
        self.send_btn.setEnabled(True)

if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
