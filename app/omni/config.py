import json
from pathlib import Path

BASE = Path.home() / "Omni_AI_Agent"
ENGINE = BASE / "engine"
MODELS_DIR = ENGINE / "models"
SERVER_BIN = ENGINE / "llama.cpp" / "build" / "bin" / "llama-server"
CONFIG_FILE = BASE / "config.json"
CHATS_DIR = BASE / "chats"

HOST = "127.0.0.1"
PORT = 8080
BASE_URL = f"http://{HOST}:{PORT}"

DEFAULTS = {
    "last_model": "",
    "temperature": 0.7,
    "web_search": False,
    "ngl": 99,            # GPU layers (99 = offload everything that fits)
    "ctx": 4096,          # context window
    "max_tokens": 1024,   # max tokens per reply
    "system_prompt": "",  # empty = default Omni persona
    "auto_load": False,   # load last model on startup
    "max_steps": 12,      # max tool calls per automation request
    "automation_mode": "safe",        # ask | safe | full   (full is never kept across launches)
    "automation_scope": "workspace",  # workspace | home | system (system is never kept across launches)
    "workspace": str(BASE / "workspace"),
}


def load() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text()))
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg: dict) -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))


def list_models() -> list[Path]:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(MODELS_DIR.glob("*.gguf"))
