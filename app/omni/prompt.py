import re
from datetime import datetime
from pathlib import Path

MAX_FILE_CHARS = 8000
MAX_FILE_BYTES = 1_000_000
HISTORY_TURNS = 10  # last N messages sent to the model

DEFAULT_PERSONA = (
    "You are Omni, a helpful offline AI assistant running locally on the user's "
    "Linux machine. Be concise and accurate. If web results or attached files are "
    "provided, use them and mention the source when relevant."
)


def system_prompt(custom: str = "") -> str:
    persona = (custom or "").strip() or DEFAULT_PERSONA
    now = datetime.now().astimezone().strftime("%A, %d %B %Y, %H:%M %Z")
    return f"{persona}\nThe current date and time is {now}."


def read_text_file(path: str) -> tuple[str, str]:
    """Return (filename, text). Scoped to the user's home directory."""
    p = Path(path).expanduser().resolve()
    home = Path.home().resolve()
    if home != p and home not in p.parents:
        raise ValueError(f"{p.name}: only files inside your home directory are allowed")
    if not p.is_file():
        raise ValueError(f"{p.name}: not a file")
    if p.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{p.name}: larger than 1 MB")
    raw = p.read_bytes()
    if b"\0" in raw[:2048]:
        raise ValueError(f"{p.name}: looks like a binary file")
    text = raw.decode("utf-8", errors="replace")
    if len(text) > MAX_FILE_CHARS:
        text = text[:MAX_FILE_CHARS] + "\n...[truncated]"
    return p.name, text


def web_search(query: str, n: int = 5) -> tuple[list[dict], str | None]:
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        with DDGS() as d:
            return list(d.text(query, max_results=n)), None
    except Exception as e:  # network down, rate limit, etc.
        return [], str(e)


_ACTION_LINE = re.compile(r"(?m)^> (?:🔧|⛔|🚫|⚠️).*\n?")


def clean_history(m: dict) -> str:
    """Hide automation action lines from the history so the model does not imitate them."""
    c = m["content"]
    if m["role"] == "assistant":
        c = _ACTION_LINE.sub("", c).strip() or "(done)"
    return c


def build_messages(history, user_text, use_web, files, status=lambda s: None, custom_system=""):
    """Returns (messages, sources). sources = [{'title','url'}] from web search."""
    parts, sources = [], []

    if files:
        status("Reading attached files…")
        for f in files:
            try:
                name, text = read_text_file(f)
                parts.append(f"[Attached file: {name}]\n```\n{text}\n```")
            except Exception as e:
                parts.append(f"[Could not read attachment: {e}]")

    if use_web:
        status("Searching the web…")
        results, err = web_search(user_text)
        if results:
            lines = []
            for i, r in enumerate(results, 1):
                lines.append(f"{i}. {r.get('title', '')}\n   {r.get('body', '')}\n   {r.get('href', '')}")
                url = str(r.get("href", ""))
                if url.startswith(("http://", "https://")):
                    sources.append({"title": str(r.get("title", "")), "url": url})
            parts.append("[Live web search results]\n" + "\n".join(lines))
        else:
            parts.append(f"[Web search returned nothing{': ' + err if err else ''}]")

    content = user_text if not parts else "\n\n".join(parts) + f"\n\nUser question: {user_text}"
    messages = [{"role": "system", "content": system_prompt(custom_system)}]
    messages += [{"role": m["role"], "content": clean_history(m)} for m in history[-HISTORY_TURNS:]]
    messages.append({"role": "user", "content": content})
    return messages, sources
