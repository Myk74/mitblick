"""Settings: where things are stored, and the AI that was set up for everyone."""
import json
import os
import threading
from pathlib import Path

DATA = Path(os.environ.get("MITBLICK_DATA", "/data"))
MEDIA = DATA / "media"
MODELS = DATA / "models"
PASSWORD = os.environ.get("MITBLICK_PASSWORD", "")  # asked once, when the first account is made
# Names under which the app may be opened. Anything else is refused, so that a foreign web page cannot reach it.
OTHER_HOSTS = {h.strip().lower() for h in os.environ.get("MITBLICK_HOSTS", "").split(",") if h.strip()}
HOSTS = {"localhost", "127.0.0.1", "[::1]"} | OTHER_HOSTS

DEFAULTS = {
    "provider": "none",  # none | openai | anthropic
    "base_url": "",
    "model": "",
    "api_key": "",
    "webhook_url": "",
    "vocabulary": "",
    "pace": "normal",  # selten | normal | oft
}
PERSONAL = ("webhook_url", "vocabulary", "pace")  # each account has its own; here only their defaults
_lock = threading.Lock()


def _file() -> Path:
    return DATA / "settings.json"


def load() -> dict:
    try:
        stored = json.loads(_file().read_text("utf-8"))
    except (OSError, ValueError):
        stored = {}
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}


def save(changes: dict) -> dict:
    with _lock:
        new = {**load(), **{k: v for k, v in changes.items() if k in DEFAULTS}}
        tmp = _file().with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=2)
        tmp.replace(_file())
        return new


def public() -> dict:
    """The AI settings as an administrator's browser may see them: without the key itself."""
    s = load()
    return {**{k: v for k, v in s.items() if k != "api_key" and k not in PERSONAL}, "has_key": bool(s["api_key"])}
