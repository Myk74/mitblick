"""What happens during and after a meeting: transcript, live hints, protocol, webhook."""
import asyncio
import logging
import time

import httpx

from . import ai, config, db, media, speech
from .voices import Voices, mend, terms

log = logging.getLogger("mitblick")
PACE = {"selten": (90, 75), "normal": (35, 20), "oft": (15, 8)}  # new words and seconds between two hints
LEFT_ALONE_S = 120  # a live meeting nobody is connected to any more is finished after this
_tasks: set[asyncio.Task] = set()


def background(work) -> None:
    task = asyncio.create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def in_worker(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(speech.worker, fn, *args)


class Live:
    """A running meeting: the browser windows that follow it, and the state of the hints."""

    def __init__(self, mid: str) -> None:
        self.mid = mid
        self.sockets: set = set()
        self.left_at = time.monotonic()
        self.hints_on = True
        self.words = 0
        self.last_hint = 0.0
        self.thinking = False
        self.translating = False
        self.voices: dict[int, Voices] = {}  # by channel; kept here so that a reconnect knows them again

    async def tell(self, message: dict) -> None:
        for ws in list(self.sockets):
            try:
                await ws.send_json(message)
            except Exception:  # the window closed; its own loop tidies up
                self.sockets.discard(ws)

    async def heard(self, channel: str, found: list[tuple[int, str, int]]) -> None:
        m = db.meeting(self.mid) if found else None
        if not m:
            return  # nothing said, or deleted meanwhile
        settings = db.personal(m["user_id"])
        for at_ms, text, voice in found:
            text = mend(text, terms(settings["vocabulary"]))
            speaker = f"{channel}-{voice}" if voice else channel
            lid = await asyncio.to_thread(db.run, "INSERT INTO lines(meeting_id,at_ms,speaker,text) VALUES(?,?,?,?)", self.mid, at_ms, speaker, text)
            self.words += len(text.split())
            await self.tell({"type": "line", "line": {"id": lid, "at_ms": at_ms, "speaker": speaker, "text": text}})
        words, seconds = PACE.get(settings["pace"], PACE["normal"])
        if self.hints_on and self.words >= words and time.monotonic() - self.last_hint > seconds:
            background(self.think())
        background(self.translate())

    async def translate(self) -> None:
        """Translates what is not translated yet; lines spoken meanwhile are taken in the next round."""
        if self.translating:
            return
        self.translating = True
        try:
            while (m := db.meeting(self.mid)) and m["translate_to"] and m["use_ai"] and ai.ready():
                todo = db.rows("SELECT id, text FROM lines WHERE meeting_id=? AND translation='' ORDER BY id DESC LIMIT 12", self.mid)[::-1]
                if not todo or not await translate_lines(todo, m["translate_to"], self):
                    return
        except ai.AiError as err:
            await self.tell({"type": "problem", "text": f"Übersetzung: {err}"})
        finally:
            self.translating = False

    async def think(self, asked: bool = False) -> None:
        if self.thinking or not ai.ready() or not (db.meeting(self.mid) or {}).get("use_ai"):
            return
        self.thinking, self.words, self.last_hint = True, 0, time.monotonic()
        try:
            lines = db.transcript(self.mid)
            earlier = [n["text"] for n in db.rows("SELECT text FROM notes WHERE meeting_id=? AND kind='hint' ORDER BY id", self.mid)]
            found = await ai.hint(db.meeting(self.mid), lines, earlier) if lines else None
            if found and self.mid in live:
                note = db.add_note(self.mid, "hint", found["text"], lines[-1]["at_ms"], found["label"])
                await self.tell({"type": "note", "note": note})
            elif asked:
                await self.tell({"type": "info", "text": "Gerade gibt es keinen sinnvollen Hinweis."})
        except ai.AiError as err:
            await self.tell({"type": "problem", "text": str(err)})
        finally:
            self.thinking = False


live: dict[str, Live] = {}
busy: set[str] = set()  # meetings whose translation or detailed notes are being written


async def translate_lines(todo: list[dict], language: str, room: Live | None = None) -> bool:
    """Whether at least one line was translated."""
    found = await ai.translate(todo, language)
    for lid, text in found.items():
        db.run("UPDATE lines SET translation=? WHERE id=?", text, lid)
        if room:
            await room.tell({"type": "translation", "id": lid, "text": text})
    return bool(found)


async def translate_all(mid: str, language: str) -> None:
    try:
        lines = db.rows("SELECT id, text FROM lines WHERE meeting_id=? ORDER BY at_ms, id", mid)
        db.run("UPDATE lines SET translation='' WHERE meeting_id=?", mid)
        for i in range(0, len(lines), 40):
            await translate_lines(lines[i : i + 40], language)
    except ai.AiError as err:
        db.update(mid, error=f"Übersetzung: {err}")
    finally:
        busy.discard(mid)


async def write_details(mid: str) -> None:
    try:
        db.update(mid, details=await ai.detailed(db.meeting(mid), db.transcript(mid)))
    except ai.AiError as err:
        db.update(mid, error=str(err))
    finally:
        busy.discard(mid)


async def comment_mark(mid: str, nid: int, at_ms: int) -> None:
    """A short word of the AI on a bookmark; without it the bookmark simply stays bare."""
    m = db.meeting(mid)
    if not m or not m["use_ai"] or not ai.ready():
        return
    try:
        if text := await ai.comment(m, db.transcript(mid), at_ms):
            db.run("UPDATE notes SET comment=? WHERE id=?", text, nid)
            if room := live.get(mid):
                await room.tell({"type": "comment", "id": nid, "text": text})
    except ai.AiError as err:
        log.warning("Bookmark comment: %s", err)


async def finish(mid: str, duration_ms: int | None = None) -> None:
    """Ends a live meeting and writes its protocol in the background. Safe to call twice."""
    m = db.meeting(mid)
    if not m or m["status"] != "live":
        return
    last = db.one("SELECT MAX(at_ms) AS at FROM lines WHERE meeting_id=?", mid)["at"] or 0
    db.update(mid, status="working", duration_ms=duration_ms if duration_ms is not None else last)
    room = live.pop(mid, None)
    if room:
        await room.tell({"type": "ended"})
    background(after(mid))


async def after(mid: str) -> None:
    m = db.meeting(mid)
    if m and m["media"]:
        path = config.MEDIA / m["media"]
        await asyncio.to_thread(media.make_seekable, path)
        if path.exists() and path.stat().st_size == 0:
            path.unlink()
            db.update(mid, media="", media_kind="")
    await write_protocol(mid)
    await send_webhook(mid)


async def write_protocol(mid: str) -> None:
    m, lines, error = db.meeting(mid), db.transcript(mid), ""
    if not m:
        return
    db.update(mid, status="working")
    if m["use_ai"] and lines and ai.ready():
        try:
            found = await ai.summarize(m, lines)
            if not db.meeting(mid):
                return  # deleted meanwhile
            db.run("DELETE FROM tasks WHERE meeting_id=? AND done=0", mid)
            kept = {t["text"] for t in db.rows("SELECT text FROM tasks WHERE meeting_id=?", mid)}
            for text, owner in found["tasks"]:
                if text not in kept:
                    db.run("INSERT INTO tasks(meeting_id,text,owner) VALUES(?,?,?)", mid, text, owner)
            db.update(mid, summary=found["summary"])
            if found["title"] and m["title"].startswith("Meeting vom "):
                db.update(mid, title=found["title"])
        except ai.AiError as err:
            error = str(err)
        except Exception:
            log.exception("The protocol could not be written")
            error = "Das Protokoll konnte nicht geschrieben werden."
    db.update(mid, status="done", error=error)


async def transcribe_file(mid: str) -> None:
    """An uploaded recording: its sound becomes the transcript, piece by piece, so a live meeting is not held up."""
    m = db.meeting(mid)
    path = config.MEDIA / m["media"]
    known = terms(db.personal(m["user_id"])["vocabulary"])

    def add(found: list[tuple[int, str, int]]) -> None:
        for at, text, voice in found:
            db.run("INSERT INTO lines(meeting_id,at_ms,speaker,text) VALUES(?,?,?,?)", mid, at, f"file-{voice}" if voice else "file", mend(text, known))

    try:
        while speech.state["status"] in ("loading", "downloading"):
            await asyncio.sleep(1)
        if speech.state["status"] != "ready":
            raise RuntimeError("Die Spracherkennung ist nicht bereit.")
        listener, pieces, total = await in_worker(speech.Listener, Voices()), media.sound(path), m["duration_ms"] or 1
        while piece := await asyncio.to_thread(next, pieces, None):
            at_ms, pcm = piece
            add(await in_worker(listener.feed, pcm, at_ms))
            db.update(mid, progress=min(0.99, at_ms / total))
        add(await in_worker(listener.flush))
        await write_protocol(mid)
        await send_webhook(mid)
    except Exception as err:
        if not db.meeting(mid):
            return  # deleted meanwhile
        log.exception("The file could not be transcribed")
        db.update(mid, status="done", error=f"Die Datei konnte nicht vollständig verarbeitet werden: {err}")


async def send_webhook(mid: str) -> None:
    m = db.meeting(mid)
    if not m or not (url := db.personal(m["user_id"])["webhook_url"]):
        return
    body = {
        "event": "meeting.completed",
        "meeting": {k: m[k] for k in ("id", "title", "started_at", "duration_ms", "summary")},
        "tasks": db.rows("SELECT text, owner, done FROM tasks WHERE meeting_id=?", mid),
        "bookmarks": db.rows("SELECT at_ms, text FROM notes WHERE meeting_id=? AND kind='mark'", mid),
    }
    for wait in (0, 5, 30):
        await asyncio.sleep(wait)
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.post(url, json=body)
            if r.status_code < 400:
                return
        except (httpx.HTTPError, httpx.InvalidURL) as err:
            log.warning("Webhook: %s", type(err).__name__)
    db.update(mid, error="Der Webhook hat das Ergebnis nicht angenommen.")


async def watch() -> None:
    """Finishes meetings whose window was closed without „Beenden“."""
    while True:
        await asyncio.sleep(10)
        for mid, room in list(live.items()):
            if not room.sockets and time.monotonic() - room.left_at > LEFT_ALONE_S:
                await finish(mid)


def recover() -> None:
    """After a restart: live meetings may be picked up again by their window, half-done work is taken up."""
    for m in db.rows("SELECT * FROM meetings WHERE status IN ('live','working','transcribing')"):
        if m["status"] == "live":
            live[m["id"]] = Live(m["id"])
        elif m["status"] == "working":
            background(after(m["id"]))
        else:
            db.run("DELETE FROM lines WHERE meeting_id=?", m["id"])
            background(transcribe_file(m["id"]))
