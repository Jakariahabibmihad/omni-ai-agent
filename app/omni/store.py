"""Persistent chat storage: one JSON file per chat in ~/Omni_AI_Agent/chats."""
import json
import os
import uuid
from datetime import datetime

from . import config


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_chat() -> dict:
    return {"id": uuid.uuid4().hex[:12], "title": "New chat",
            "created": _now(), "updated": _now(), "messages": []}


def _path(cid: str):
    safe = "".join(c for c in str(cid) if c.isalnum())
    return config.CHATS_DIR / f"{safe}.json"


def save_chat(chat: dict, touch: bool = True) -> None:
    if touch:
        chat["updated"] = _now()
    config.CHATS_DIR.mkdir(parents=True, exist_ok=True)
    p = _path(chat["id"])
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(chat, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)  # atomic: never leaves a half-written chat


def load_chat(cid: str):
    try:
        data = json.loads(_path(cid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        return None
    data["messages"] = [
        m for m in data["messages"]
        if isinstance(m, dict) and m.get("role") in ("user", "assistant")
        and isinstance(m.get("content"), str)
    ]
    data.setdefault("id", cid)
    data.setdefault("title", "New chat")
    return data


def list_chats() -> list[dict]:
    items = []
    if not config.CHATS_DIR.exists():
        return items
    for p in config.CHATS_DIR.glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and "id" in d:
            items.append({"id": d["id"], "title": d.get("title", "New chat"),
                          "updated": d.get("updated", "")})
    items.sort(key=lambda x: x["updated"], reverse=True)
    return items


def delete_chat(cid: str) -> None:
    try:
        _path(cid).unlink()
    except OSError:
        pass
