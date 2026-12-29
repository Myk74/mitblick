"""Mitblick: the web server. The browser records, this side writes down, thinks along and stores."""
import asyncio
import hmac
import logging
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import accounts, ai, config, db, files, media, meetings, speech
from .voices import Voices

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open_db()
    speech.start()
    meetings.recover()
    watcher = asyncio.create_task(meetings.watch())
    yield
    watcher.cancel()


app = FastAPI(title="Mitblick", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# ── Who may come in ────────────────────────────────────────────────────────────────────────────────

def _host(value: str) -> str:
    try:
        name = urlsplit(f"//{value}").hostname or ""
    except ValueError:
        return ""
    return f"[{name}]" if ":" in name else name


def refused(conn: Request | WebSocket, writes: bool) -> str | None:
    """Why this request is not served: a foreign name (DNS rebinding) or a foreign page (cross-site request)."""
    host = conn.headers.get("host", "")
    if _host(host) not in config.HOSTS:
        return "Unter diesem Namen ist Mitblick nicht freigegeben. Tragen Sie ihn in MITBLICK_HOSTS ein."
    origin = conn.headers.get("origin")
    if writes and origin and urlsplit(origin).netloc.lower() != host.lower():
        return "Anfragen von anderen Webseiten sind nicht erlaubt."
    return None


def signed_in(conn: Request | WebSocket) -> dict | None:
    return accounts.who(conn.cookies.get("mitblick", ""))


def me_(request: Request) -> dict:
    return request.state.me


def admin_(request: Request) -> dict:
    if not request.state.me["admin"]:
        raise HTTPException(403, "Das darf nur ein Administrator.")
    return request.state.me


Me = Annotated[dict, Depends(me_)]
Admin = Annotated[dict, Depends(admin_)]
OPEN = ("/api/login", "/api/setup", "/api/state", "/api/health")  # everything else needs an account
FIRST = ("/api/password", "/api/logout")  # all that a password given by the administrator is good for


@app.middleware("http")
async def guard(request: Request, call_next):
    if reason := refused(request, request.method not in ("GET", "HEAD")):
        return JSONResponse({"detail": reason}, 403)
    path = request.url.path
    if path.startswith("/api/") and path not in OPEN:
        request.state.me = signed_in(request)
        if not request.state.me:
            return JSONResponse({"detail": "Bitte melden Sie sich an."}, 401)
        if request.state.me["must_change"] and path not in FIRST:
            return JSONResponse({"detail": "Bitte legen Sie zuerst ein eigenes Passwort fest."}, 403)
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if not path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def let_in(request: Request, response: Response, uid: int) -> None:
    safe = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto", ""))
    # The server decides how long it is good for; the browser just keeps it.
    response.set_cookie("mitblick", accounts.sign_in(uid), httponly=True, samesite="strict", secure=safe, max_age=400 * 86400)


def good_password(password: str) -> str:
    if len(password) < accounts.MIN_PASSWORD:
        raise HTTPException(422, f"Das Passwort braucht mindestens {accounts.MIN_PASSWORD} Zeichen.")
    return password


def good_name(name: str) -> str:
    if not (name := " ".join(name.split())):
        raise HTTPException(422, "Der Benutzername fehlt.")
    return name


class Login(BaseModel):
    name: str = Field(max_length=60)
    password: str = Field(max_length=500)


class Setup(Login):
    code: str = Field("", max_length=500)


@app.post("/api/setup")
async def setup(body: Setup, request: Request, response: Response):
    """Makes the first account. Where others can reach the app, only who knows MITBLICK_PASSWORD may do that."""
    if db.one("SELECT 1 FROM users"):
        raise HTTPException(409, "Es gibt schon ein Konto. Bitte melden Sie sich an.")
    if config.OTHER_HOSTS and not config.PASSWORD:
        raise HTTPException(403, "Bitte setzen Sie zuerst MITBLICK_PASSWORD und starten Sie Mitblick neu.")
    if accounts.waiting(""):
        raise HTTPException(429, "Zu viele Versuche. Bitte warten Sie eine Minute.")
    if config.PASSWORD and not hmac.compare_digest(body.code.encode(), config.PASSWORD.encode()):
        accounts.missed("")
        raise HTTPException(401, "Das Einrichtungspasswort stimmt nicht.")
    uid = await asyncio.to_thread(accounts.first, good_name(body.name), good_password(body.password))
    if not uid:
        raise HTTPException(409, "Es gibt schon ein Konto. Bitte melden Sie sich an.")
    let_in(request, response, uid)
    return {}


@app.post("/api/login")
async def login(body: Login, request: Request, response: Response):
    name = " ".join(body.name.split())
    if accounts.waiting(name):
        raise HTTPException(429, "Zu viele Versuche. Bitte warten Sie eine Minute.")
    user = await asyncio.to_thread(accounts.check, name, body.password)
    if not user:
        raise HTTPException(401, "Benutzername oder Passwort stimmt nicht.")
    let_in(request, response, user["id"])
    return {}


@app.post("/api/logout")
def logout(me: Me, request: Request, response: Response):
    accounts.sign_out(request.cookies.get("mitblick", ""))
    response.delete_cookie("mitblick")
    return {}


class NewPassword(BaseModel):
    old: str = Field(max_length=500)
    new: str = Field(max_length=500)


@app.post("/api/password")
async def change_password(me: Me, body: NewPassword, request: Request, response: Response):
    """Signs out every other browser of this account."""
    if accounts.waiting(me["name"]):
        raise HTTPException(429, "Zu viele Versuche. Bitte warten Sie eine Minute.")
    new = good_password(body.new)
    if new == body.old:
        raise HTTPException(422, "Bitte wählen Sie ein anderes Passwort als bisher.")
    if not await asyncio.to_thread(accounts.check, me["name"], body.old):
        raise HTTPException(403, "Das bisherige Passwort stimmt nicht.")
    await asyncio.to_thread(accounts.set_password, me["id"], new, False)
    let_in(request, response, me["id"])
    return {}


# ── Accounts, for administrators ───────────────────────────────────────────────────────────────────

class NewUser(BaseModel):
    name: str = Field(max_length=60)
    password: str = Field(max_length=500)
    admin: bool = False


class UserChange(BaseModel):
    password: str | None = Field(None, max_length=500)
    admin: bool | None = None


@app.get("/api/users")
def users(me: Admin):
    return db.rows("SELECT id, name, admin, must_change, created_at, id=? AS me FROM users ORDER BY name", me["id"])


@app.post("/api/users")
def add_user(me: Admin, body: NewUser):
    name, value = good_name(body.name), accounts.hashed(good_password(body.password))
    try:
        db.run("INSERT INTO users(name,password,admin,must_change,created_at) VALUES(?,?,?,1,?)", name, value, int(body.admin), db.now_ms())
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Diesen Benutzernamen gibt es schon.") from None
    return {}


def other_user(me: dict, uid: int) -> dict:
    """Never the own account: so there is always an administrator left."""
    if uid == me["id"]:
        raise HTTPException(409, "Das geht nicht mit dem eigenen Konto.")
    if found := db.one("SELECT id FROM users WHERE id=?", uid):
        return found
    raise HTTPException(404, "Dieses Konto gibt es nicht (mehr).")


@app.patch("/api/users/{uid}")
def change_user(me: Admin, uid: int, body: UserChange):
    other_user(me, uid)
    if body.password is not None:
        accounts.set_password(uid, good_password(body.password), True)
    if body.admin is not None:
        db.run("UPDATE users SET admin=? WHERE id=?", int(body.admin), uid)
    return {}


@app.delete("/api/users/{uid}")
async def delete_user(me: Admin, uid: int):
    """With everything that belongs to it."""
    other_user(me, uid)
    theirs = db.rows("SELECT id, media FROM meetings WHERE user_id=?", uid)
    rooms = [room for m in theirs if (room := meetings.live.pop(m["id"], None))]
    db.run("DELETE FROM users WHERE id=?", uid)
    for room in rooms:
        for ws in list(room.sockets):
            await ws.close(4404)
    for m in theirs:
        if m["media"]:
            (config.MEDIA / m["media"]).unlink(missing_ok=True)
    return {}


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/state")
def state(request: Request):
    if not db.one("SELECT 1 FROM users"):
        return {"setup": True, "code": bool(config.PASSWORD), "blocked": bool(config.OTHER_HOSTS and not config.PASSWORD)}
    if not (user := signed_in(request)):
        return {"login": True}
    return {"user": {"name": user["name"], "admin": bool(user["admin"]), "must_change": bool(user["must_change"])}, "speech": speech.state, "ai": ai.ready()}


@app.post("/api/speech/retry")
def retry_speech(me: Me):
    if speech.state["status"] == "failed":
        speech.start()
    return {}


# ── Meetings ───────────────────────────────────────────────────────────────────────────────────────

def get(me: dict, mid: str) -> dict:
    if m := db.one("SELECT * FROM meetings WHERE id=? AND user_id=?", mid, me["id"]):
        return m
    raise HTTPException(404, "Dieses Meeting gibt es nicht (mehr).")


def own_part(me: dict, table: str, row: int) -> None:
    """Lines, notes and tasks belong to whom their meeting belongs."""
    if not db.one(f"SELECT 1 FROM {table} x JOIN meetings m ON m.id=x.meeting_id WHERE x.id=? AND m.user_id=?", row, me["id"]):
        raise HTTPException(404, "Diesen Eintrag gibt es nicht (mehr).")


class NewMeeting(BaseModel):
    title: str = Field("", max_length=200)
    mode: str = Field("online", pattern="^(online|room)$")
    use_ai: bool = True
    kind: str = Field("allgemein", max_length=30)
    topic_id: int | None = None
    prep: str = Field("", max_length=20_000)
    file_ids: list[int] = Field([], max_length=50)
    translate_to: str = Field("", max_length=40, pattern=r"^[\w ()-]*$")


def known_topic(me: dict, tid: int | None) -> int | None:
    return tid if tid and db.one("SELECT id FROM topics WHERE id=? AND user_id=?", tid, me["id"]) else None


def default_title() -> str:
    return time.strftime("Meeting vom %d.%m.%Y, %H:%M")


@app.post("/api/meetings")
def create(me: Me, body: NewMeeting):
    if speech.state["status"] != "ready":
        raise HTTPException(409, "Die Spracherkennung ist noch nicht bereit.")
    m = db.new_meeting(me["id"], body.title.strip() or default_title(), body.mode, "live", body.use_ai)
    db.update(m["id"], kind=body.kind if body.kind in ai.KINDS else "allgemein", topic_id=known_topic(me, body.topic_id), prep=body.prep.strip(), translate_to=body.translate_to.strip())
    for fid in body.file_ids:
        db.run("INSERT OR IGNORE INTO meeting_files(meeting_id,file_id) SELECT ?, id FROM files WHERE id=? AND user_id=?", m["id"], fid, me["id"])
    m = db.meeting(m["id"])
    meetings.live[m["id"]] = meetings.Live(m["id"])
    return m


@app.get("/api/meetings")
def list_meetings(me: Me, q: str = ""):
    fields = "m.id,m.title,m.mode,m.status,m.started_at,m.duration_ms,m.media_kind,m.progress,m.topic_id,(SELECT COUNT(*) FROM tasks t WHERE t.meeting_id=m.id AND t.done=0) AS open_tasks"
    q = q.strip()
    if not q:
        return db.rows(f"SELECT {fields} FROM meetings m WHERE m.user_id=? ORDER BY m.started_at DESC", me["id"])
    like = "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
    return db.rows(
        f"SELECT {fields}, (SELECT text FROM lines l WHERE l.meeting_id=m.id AND l.text LIKE ?1 ESCAPE '\\' LIMIT 1) AS found FROM meetings m "
        "WHERE m.user_id=?2 AND (m.title LIKE ?1 ESCAPE '\\' OR m.summary LIKE ?1 ESCAPE '\\' OR EXISTS(SELECT 1 FROM lines l WHERE l.meeting_id=m.id AND l.text LIKE ?1 ESCAPE '\\')) ORDER BY m.started_at DESC",
        like, me["id"],
    )


@app.get("/api/meetings/{mid}")
def read(me: Me, mid: str):
    return {
        "meeting": get(me, mid),
        "lines": db.transcript(mid),
        "notes": db.rows("SELECT * FROM notes WHERE meeting_id=? ORDER BY id", mid),
        "tasks": db.rows("SELECT * FROM tasks WHERE meeting_id=? ORDER BY id", mid),
        "names": db.names(mid),
        "files": db.rows("SELECT f.id, f.name FROM files f JOIN meeting_files x ON x.file_id=f.id WHERE x.meeting_id=? ORDER BY f.name", mid),
        "busy": mid in meetings.busy,
    }


class Change(BaseModel):
    title: str | None = Field(None, max_length=200)
    topic_id: int | None = None
    kind: str | None = Field(None, max_length=30)


@app.patch("/api/meetings/{mid}")
def change(me: Me, mid: str, body: Change):
    get(me, mid)
    if body.title and body.title.strip():
        db.update(mid, title=body.title.strip())
    if "topic_id" in body.model_fields_set:
        db.update(mid, topic_id=known_topic(me, body.topic_id))
    if body.kind in ai.KINDS:
        db.update(mid, kind=body.kind)
    return db.meeting(mid)


@app.delete("/api/meetings/{mid}")
def delete(me: Me, mid: str):
    m = get(me, mid)
    meetings.live.pop(mid, None)
    db.run("DELETE FROM meetings WHERE id=?", mid)
    if m["media"]:
        (config.MEDIA / m["media"]).unlink(missing_ok=True)
    return {}


class End(BaseModel):
    duration_ms: int = Field(ge=0, le=7 * 86_400_000)


@app.post("/api/meetings/{mid}/finish")
async def finish(me: Me, mid: str, body: End):
    get(me, mid)
    await meetings.finish(mid, body.duration_ms)
    return db.meeting(mid)


@app.post("/api/meetings/{mid}/protocol")
async def protocol(me: Me, mid: str):
    m = get(me, mid)
    if m["status"] != "done":
        raise HTTPException(409, "Dieses Meeting wird gerade noch verarbeitet.")
    if not ai.ready():
        raise HTTPException(409, "Es ist noch keine KI eingerichtet. Das macht ein Administrator unter „Einstellungen“.")
    db.update(mid, status="working", use_ai=1)  # asking for it by hand is the consent
    meetings.background(meetings.write_protocol(mid))
    return db.meeting(mid)


class Language(BaseModel):
    language: str = Field(max_length=40, pattern=r"^[\w ()-]*$")


def claim(me: dict, mid: str) -> None:
    """One longer AI job per meeting at a time."""
    if get(me, mid)["status"] != "done" or mid in meetings.busy:
        raise HTTPException(409, "Dieses Meeting wird gerade noch verarbeitet.")
    if not ai.ready():
        raise HTTPException(409, "Es ist noch keine KI eingerichtet. Das macht ein Administrator unter „Einstellungen“.")
    db.update(mid, error="")
    meetings.busy.add(mid)


@app.post("/api/meetings/{mid}/translate")
async def translate(me: Me, mid: str, body: Language):
    """While it runs: sets or ends the live translation. Afterwards: translates the whole transcript."""
    m = get(me, mid)
    if room := meetings.live.get(mid):
        if body.language != m["translate_to"]:
            db.run("UPDATE lines SET translation='' WHERE meeting_id=?", mid)
        db.update(mid, translate_to=body.language)
        meetings.background(room.translate())
        return {}
    if not body.language:
        db.update(mid, translate_to="")
        db.run("UPDATE lines SET translation='' WHERE meeting_id=?", mid)
        return {}
    claim(me, mid)
    db.update(mid, translate_to=body.language)
    meetings.background(meetings.translate_all(mid, body.language))
    return {}


@app.post("/api/meetings/{mid}/details")
async def details(me: Me, mid: str):
    claim(me, mid)
    meetings.background(meetings.write_details(mid))
    return {}


class Name(BaseModel):
    key: str = Field(pattern=r"^(you|(them|room|file)(-\d{1,3})?)$")
    name: str = Field(max_length=80)


@app.put("/api/meetings/{mid}/speakers")
def name_speaker(me: Me, mid: str, body: Name):
    """Names a voice. A name another voice already has joins the two: that is how a voice split by mistake is mended."""
    get(me, mid)
    name = body.name.strip()
    twin = db.one("SELECT key FROM speakers WHERE meeting_id=? AND name=? AND key<>?", mid, name, body.key) if name else None
    db.run("DELETE FROM speakers WHERE meeting_id=? AND key=?", mid, body.key)
    if twin and mid not in meetings.live:
        db.run("UPDATE lines SET speaker=? WHERE meeting_id=? AND speaker=?", twin["key"], mid, body.key)
    elif name:
        db.run("INSERT INTO speakers(meeting_id,key,name) VALUES(?,?,?)", mid, body.key, name)
    return db.names(mid)


class Line(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


@app.patch("/api/lines/{lid}")
def edit_line(me: Me, lid: int, body: Line):
    own_part(me, "lines", lid)
    if body.text.strip():
        db.run("UPDATE lines SET text=?, translation='' WHERE id=?", body.text.strip(), lid)
    return {}


# ── The recording ──────────────────────────────────────────────────────────────────────────────────

TYPES = {"mp4": "video/mp4", "webm": "video/webm", "m4a": "audio/mp4", "mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "opus": "audio/ogg", "flac": "audio/flac", "mov": "video/quicktime", "mkv": "video/x-matroska"}


@app.post("/api/meetings/{mid}/media")
async def add_media(me: Me, mid: str, seq: int, request: Request, ext: str = "", kind: str = "", offset_ms: int = 0):
    """The next piece of the recording. The browser sends them one after the other and repeats one that got no answer."""
    m = get(me, mid)
    if seq == 0 and not m["media"]:
        if ext not in ("mp4", "webm") or kind not in ("video", "audio"):
            raise HTTPException(422, "Unbekanntes Format.")
        db.update(mid, media=f"{mid}.{ext}", media_kind=kind, media_offset_ms=max(0, offset_ms))
        m = db.meeting(mid)
    if m["status"] != "live" or not m["media"]:
        raise HTTPException(409, "Die Aufnahme ist schon beendet.")
    if seq < m["media_seq"]:
        return {}  # had it already
    if seq > m["media_seq"]:
        raise HTTPException(409, "Ein Stück der Aufnahme fehlt.")
    body = await request.body()
    if len(body) > 64 << 20:
        raise HTTPException(413, "Das Stück ist zu groß.")

    def write() -> None:
        with open(config.MEDIA / m["media"], "ab") as f:
            f.write(body)

    try:
        await asyncio.to_thread(write)
    except OSError:
        raise HTTPException(507, "Die Aufnahme kann nicht gespeichert werden. Ist die Festplatte voll?") from None
    db.update(mid, media_seq=seq + 1)
    return {}


@app.get("/api/meetings/{mid}/media")
def get_media(me: Me, mid: str, download: bool = False):
    m = get(me, mid)
    path = config.MEDIA / m["media"]
    if not m["media"] or not path.exists():
        raise HTTPException(404, "Zu diesem Meeting gibt es keine Aufnahme.")
    kind = TYPES.get(path.suffix[1:], "application/octet-stream")
    if m["media_kind"] == "audio":
        kind = kind.replace("video/", "audio/")
    return FileResponse(path, media_type=kind, filename=safe_name(m["title"]) + path.suffix if download else None)


@app.post("/api/upload")
async def upload(me: Me, request: Request, name: str, use_ai: bool = True):
    """A finished recording, for example from Teams or Zoom, as the raw body."""
    ext = Path(name).suffix[1:].lower()
    if ext not in TYPES:
        raise HTTPException(422, "Dieses Format wird nicht unterstützt. Möglich sind " + ", ".join(TYPES) + ".")
    size = int(request.headers.get("content-length") or 0)
    if size > shutil.disk_usage(config.MEDIA).free - (200 << 20):
        raise HTTPException(507, "Für diese Datei ist nicht genug Platz frei.")
    part = config.MEDIA / f"{secrets.token_hex(16)}.part"
    try:
        with open(part, "wb") as f:
            async for chunk in request.stream():
                await asyncio.to_thread(f.write, chunk)
        kind, length = await asyncio.to_thread(media.probe, part)
        if not kind:
            raise HTTPException(422, "Die Datei enthält weder Ton noch Video, oder sie ist beschädigt.")
        m = db.new_meeting(me["id"], Path(name).stem[:200] or default_title(), "file", "transcribing", use_ai)
        target = f"{m['id']}.{ext}"
        part.replace(config.MEDIA / target)
    finally:
        part.unlink(missing_ok=True)
    db.update(m["id"], media=target, media_kind=kind, duration_ms=length)
    meetings.background(meetings.transcribe_file(m["id"]))
    return db.meeting(m["id"])


# ── Live sound ─────────────────────────────────────────────────────────────────────────────────────

SPEAKERS = {0: "you", 1: "them", 2: "room"}


@app.websocket("/api/meetings/{mid}/live")
async def live(ws: WebSocket, mid: str):
    """Binary messages: 1 byte channel, 3 spare, 4 bytes start in ms (little endian), then 16 kHz 16-bit mono sound."""
    room = meetings.live.get(mid)
    user = signed_in(ws)
    if refused(ws, True) or not user or user["must_change"] or not room or not db.one("SELECT 1 FROM meetings WHERE id=? AND user_id=?", mid, user["id"]):
        await ws.close(4404)
        return
    if speech.state["status"] != "ready":
        await ws.close(4503)  # just restarted: the window keeps the sound and comes back
        return
    await ws.accept()
    room.sockets.add(ws)
    listeners: dict[int, speech.Listener] = {}
    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if data := message.get("bytes"):
                channel = data[0]
                if channel not in SPEAKERS or len(data) % 2 or len(data) > 1 << 20:
                    continue
                if channel not in listeners:
                    # The own microphone is one person; the others and a room are told apart.
                    voices = None if channel == 0 else room.voices.setdefault(channel, Voices())
                    listeners[channel] = await meetings.in_worker(speech.Listener, voices)
                found = await meetings.in_worker(listeners[channel].feed, data[8:], int.from_bytes(data[4:8], "little"))
                await room.heard(SPEAKERS[channel], found)
            elif text := message.get("text"):
                if text == "end":
                    break
                if text == "hint":
                    meetings.background(room.think(asked=True))
                if text in ("hints:on", "hints:off"):
                    room.hints_on = text == "hints:on"
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for channel, listener in listeners.items():
            await room.heard(SPEAKERS[channel], await meetings.in_worker(listener.flush))
        room.sockets.discard(ws)
        room.left_at = time.monotonic()
        try:
            await ws.close()  # tells the window that every word has been written down
        except RuntimeError:
            pass


# ── Notes, questions, tasks ────────────────────────────────────────────────────────────────────────

class Mark(BaseModel):
    at_ms: int = Field(ge=0)
    text: str = Field("", max_length=1000)


@app.post("/api/meetings/{mid}/marks")
async def mark(me: Me, mid: str, body: Mark):
    get(me, mid)
    text = body.text.strip()
    if not text:
        near = db.one("SELECT text FROM lines WHERE meeting_id=? AND at_ms<=? ORDER BY at_ms DESC, id DESC LIMIT 1", mid, body.at_ms)
        text = near["text"] if near else "Lesezeichen"
    note = db.add_note(mid, "mark", text, body.at_ms)
    meetings.background(meetings.comment_mark(mid, note["id"], body.at_ms))
    return note


@app.delete("/api/notes/{nid}")
def delete_note(me: Me, nid: int):
    own_part(me, "notes", nid)
    db.run("DELETE FROM notes WHERE id=?", nid)
    return {}


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    at_ms: int = Field(0, ge=0)
    image: str | None = Field(None, max_length=8_000_000, pattern=r"^[A-Za-z0-9+/=]+$")


@app.post("/api/meetings/{mid}/ask")
async def ask(me: Me, mid: str, body: Question):
    m = get(me, mid)
    chat = [n["text"] for n in db.rows("SELECT text FROM notes WHERE meeting_id=? AND kind='chat' ORDER BY id", mid)]
    try:
        said = await ai.answer(m, db.transcript(mid), body.question, list(zip(chat[::2], chat[1::2])), body.image)
    except ai.AiError as err:
        raise HTTPException(502, str(err)) from None
    get(me, mid)
    return [db.add_note(mid, "chat", body.question, body.at_ms, "frage"), db.add_note(mid, "chat", said, body.at_ms, "antwort")]


@app.get("/api/tasks")
def tasks(me: Me):
    return db.rows("SELECT t.*, m.title AS meeting_title, m.started_at FROM tasks t JOIN meetings m ON m.id=t.meeting_id WHERE m.user_id=? ORDER BY t.done, m.started_at DESC, t.id", me["id"])


class NewTask(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    owner: str = Field("", max_length=100)


@app.post("/api/meetings/{mid}/tasks")
def add_task(me: Me, mid: str, body: NewTask):
    get(me, mid)
    return db.one("SELECT * FROM tasks WHERE id=?", db.run("INSERT INTO tasks(meeting_id,text,owner) VALUES(?,?,?)", mid, body.text.strip(), body.owner.strip()))


class Done(BaseModel):
    done: bool


@app.patch("/api/tasks/{tid}")
def set_task(me: Me, tid: int, body: Done):
    own_part(me, "tasks", tid)
    db.run("UPDATE tasks SET done=? WHERE id=?", int(body.done), tid)
    return {}


@app.delete("/api/tasks/{tid}")
def delete_task(me: Me, tid: int):
    own_part(me, "tasks", tid)
    db.run("DELETE FROM tasks WHERE id=?", tid)
    return {}


# ── Topics, files, questions across meetings, statistics ───────────────────────────────────────────

class Topic(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    about: str = Field("", max_length=10_000)


def topic(me: dict, tid: int) -> dict:
    if found := db.one("SELECT * FROM topics WHERE id=? AND user_id=?", tid, me["id"]):
        return found
    raise HTTPException(404, "Dieses Thema gibt es nicht (mehr).")


@app.get("/api/topics")
def topics(me: Me):
    return db.rows("SELECT t.id, t.name, t.about, (SELECT COUNT(*) FROM meetings m WHERE m.topic_id=t.id) AS meetings FROM topics t WHERE t.user_id=? ORDER BY t.name COLLATE NOCASE", me["id"])


@app.post("/api/topics")
def new_topic(me: Me, body: Topic):
    if not body.name.strip():
        raise HTTPException(422, "Das Thema braucht einen Namen.")
    return topic(me, db.run("INSERT INTO topics(user_id,name,about) VALUES(?,?,?)", me["id"], body.name.strip(), body.about.strip()))


@app.get("/api/topics/{tid}")
def read_topic(me: Me, tid: int):
    return {
        "topic": topic(me, tid),
        "meetings": db.rows("SELECT id, title, started_at, duration_ms FROM meetings WHERE topic_id=? ORDER BY started_at DESC", tid),
        "files": db.rows("SELECT id, name, LENGTH(text) AS length FROM files WHERE topic_id=? ORDER BY name", tid),
        "tasks": db.rows("SELECT t.*, m.title AS meeting_title FROM tasks t JOIN meetings m ON m.id=t.meeting_id WHERE m.topic_id=? AND t.done=0 ORDER BY m.started_at DESC, t.id", tid),
    }


@app.put("/api/topics/{tid}")
def edit_topic(me: Me, tid: int, body: Topic):
    topic(me, tid)
    if body.name.strip():
        db.run("UPDATE topics SET name=?, about=? WHERE id=?", body.name.strip(), body.about.strip(), tid)
    return topic(me, tid)


@app.delete("/api/topics/{tid}")
def delete_topic(me: Me, tid: int):
    """Its meetings and files stay, without a topic."""
    db.run("DELETE FROM topics WHERE id=? AND user_id=?", tid, me["id"])
    return {}


# Meetings that were kept away from the AI stay away from questions and overviews across meetings too.
FOR_AI = "SELECT * FROM meetings WHERE user_id=? AND use_ai=1 AND status='done'"


@app.post("/api/topics/{tid}/insight")
async def insight(me: Me, tid: int):
    t = topic(me, tid)
    found = db.rows(FOR_AI + " AND topic_id=? AND summary<>'' ORDER BY started_at DESC", me["id"], tid)
    if not found:
        raise HTTPException(409, "Dafür braucht das Thema mindestens ein Meeting mit Protokoll.")
    try:
        text = await ai.insight(t, found)
    except ai.AiError as err:
        raise HTTPException(502, str(err)) from None
    db.run("UPDATE topics SET insight=?, insight_at=? WHERE id=?", text, db.now_ms(), tid)
    return topic(me, tid)


@app.get("/api/files")
def list_files(me: Me):
    return db.rows("SELECT f.id, f.name, f.topic_id, LENGTH(f.text) AS length, t.name AS topic FROM files f LEFT JOIN topics t ON t.id=f.topic_id WHERE f.user_id=? ORDER BY f.name COLLATE NOCASE", me["id"])


@app.post("/api/files")
async def add_file(me: Me, request: Request, name: str, topic_id: int | None = None):
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > 50 << 20:
            raise HTTPException(413, "Die Datei ist größer als 50 MB.")
    try:
        text = await asyncio.to_thread(files.read, name, bytes(data))
    except files.FileError as err:
        raise HTTPException(422, str(err)) from None
    fid = db.run("INSERT INTO files(user_id,topic_id,name,text,created_at) VALUES(?,?,?,?,?)", me["id"], known_topic(me, topic_id), name[:200], text, db.now_ms())
    return {"id": fid, "name": name[:200], "length": len(text)}


@app.delete("/api/files/{fid}")
def delete_file(me: Me, fid: int):
    db.run("DELETE FROM files WHERE id=? AND user_id=?", fid, me["id"])
    return {}


class AskAll(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    topic_id: int | None = None


def with_sources(row: dict) -> dict:
    ids = [i for i in row["sources"].split(",") if i]
    return {**row, "sources": [m for i in ids if (m := db.one("SELECT id, title, started_at FROM meetings WHERE id=?", i))]}


@app.get("/api/asks")
def asks(me: Me):
    return [with_sources(r) for r in db.rows("SELECT * FROM asks WHERE user_id=? ORDER BY id DESC LIMIT 50", me["id"])]


@app.post("/api/asks")
async def ask_all(me: Me, body: AskAll):
    t = topic(me, body.topic_id) if body.topic_id else None
    found = db.rows(FOR_AI + (" AND topic_id=?" if t else "") + " ORDER BY started_at DESC", me["id"], *([t["id"]] if t else []))
    history = db.rows("SELECT question, answer FROM asks WHERE user_id=? AND topic_id IS ? AND created_at>? ORDER BY id DESC LIMIT 3", me["id"], t["id"] if t else None, db.now_ms() - 3_600_000)[::-1]
    try:
        said, used = await ai.answer_all(me["id"], found, t, body.question, [(h["question"], h["answer"]) for h in history])
    except ai.AiError as err:
        raise HTTPException(502, str(err)) from None
    return with_sources(db.one("SELECT * FROM asks WHERE id=?", db.run("INSERT INTO asks(user_id,topic_id,question,answer,sources,created_at) VALUES(?,?,?,?,?,?)", me["id"], t["id"] if t else None, body.question, said, ",".join(used), db.now_ms())))


@app.delete("/api/asks")
def clear_asks(me: Me):
    db.run("DELETE FROM asks WHERE user_id=?", me["id"])
    return {}


@app.get("/api/stats")
def stats(me: Me):
    """Twelve weeks of meetings, and how much of what was said was said by the person."""
    today = time.localtime()
    monday = time.mktime((today.tm_year, today.tm_mon, today.tm_mday - today.tm_wday, 0, 0, 0, 0, 0, -1))
    done = db.rows("SELECT id, title, started_at, duration_ms, mode FROM meetings WHERE user_id=? AND status='done'", me["id"])
    weeks = []
    for back in range(11, -1, -1):
        start, end = (time.localtime(monday - back * 7 * 86400 + 43200), time.localtime(monday - (back - 1) * 7 * 86400 + 43200))
        a, b = (time.mktime((d.tm_year, d.tm_mon, d.tm_mday, 0, 0, 0, 0, 0, -1)) * 1000 for d in (start, end))
        mine = [m for m in done if a <= m["started_at"] < b]
        weeks.append({"start": int(a), "meetings": len(mine), "duration_ms": sum(m["duration_ms"] for m in mine)})
    # Words are counted by their gaps; only online meetings know which voice is the person's own.
    words = {r["me"]: r["n"] for r in db.rows(
        "SELECT l.speaker='you' AS me, SUM(LENGTH(l.text)-LENGTH(REPLACE(l.text,' ',''))+1) AS n FROM lines l JOIN meetings m ON m.id=l.meeting_id WHERE m.user_id=? AND m.mode='online' AND m.status='done' GROUP BY me", me["id"])}
    tasks = db.one("SELECT COUNT(*) AS total, COALESCE(SUM(t.done),0) AS done FROM tasks t JOIN meetings m ON m.id=t.meeting_id WHERE m.user_id=?", me["id"])
    return {"meetings": len(done), "duration_ms": sum(m["duration_ms"] for m in done), "weeks": weeks, "words_me": words.get(1, 0), "words_others": words.get(0, 0), "tasks": tasks["total"], "tasks_done": tasks["done"]}


# ── Export and settings ────────────────────────────────────────────────────────────────────────────

def safe_name(title: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title).strip(" .")[:100] or "Meeting"


@app.get("/api/meetings/{mid}/export")
def export(me: Me, mid: str):
    data = read(me, mid)
    m = data["meeting"]
    out = [f"# {m['title']}", time.strftime("%d.%m.%Y, %H:%M", time.localtime(m["started_at"] / 1000)) + f" · {ai.clock(m['duration_ms'])}"]
    if m["summary"]:
        out.append(m["summary"])
    if m["details"]:
        out.append("# Ausführliche Notizen\n\n" + m["details"])
    if data["tasks"]:
        out.append("## Aufgaben\n" + "\n".join(f"- [{'x' if t['done'] else ' '}] {t['text']}" + (f" ({t['owner']})" if t["owner"] else "") for t in data["tasks"]))
    if marks := [n for n in data["notes"] if n["kind"] == "mark"]:
        out.append("## Lesezeichen\n" + "\n".join(f"- {ai.clock(n['at_ms'])} {n['text']}" + (f" ({n['comment']})" if n["comment"] else "") for n in marks))
    out.append("## Transkript\n" + "\n".join(f"**{ai.clock(l['at_ms'])} {ai.speaker(l['speaker'], data['names'])}:** {l['text']}  " + (f"\n_{l['translation']}_  " if l["translation"] else "") for l in data["lines"]))
    return PlainTextResponse("\n\n".join(out) + "\n", media_type="text/markdown", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(safe_name(m['title']))}.md"})


def http_url(url: str) -> str:
    url = url.strip()
    if url and (urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname):
        raise HTTPException(422, "Die Adresse muss mit http:// oder https:// beginnen.")
    return url


class Settings(BaseModel):
    webhook_url: str = Field("", max_length=1000)
    vocabulary: str = Field("", max_length=20_000)
    pace: str = Field("normal", pattern="^(selten|normal|oft)$")


class AiSettings(BaseModel):
    provider: str = Field(pattern="^(none|openai|anthropic)$")
    base_url: str = Field("", max_length=500)
    model: str = Field("", max_length=200)
    api_key: str | None = Field(None, max_length=1000)  # None leaves the stored one


@app.get("/api/settings")
def get_settings(me: Me):
    used = 0
    for m in db.rows("SELECT media FROM meetings WHERE user_id=? AND media<>''", me["id"]):
        path = config.MEDIA / m["media"]
        used += path.stat().st_size if path.exists() else 0
    return {**db.personal(me["id"]), "ai": config.public() if me["admin"] else None, "media_bytes": used, "free_bytes": shutil.disk_usage(config.MEDIA).free}


@app.put("/api/settings")
def put_settings(me: Me, body: Settings):
    db.run("UPDATE users SET settings=? WHERE id=?", db.dump({**body.model_dump(), "webhook_url": http_url(body.webhook_url)}), me["id"])
    return {}


@app.put("/api/ai")
def put_ai(me: Admin, body: AiSettings):
    """The AI is the same for all accounts."""
    changes = body.model_dump(exclude_none=True)
    changes.update(base_url=http_url(body.base_url), model=body.model.strip())
    old = config.load()
    if body.api_key is None and (changes["provider"], changes["base_url"]) != (old["provider"], old["base_url"]):
        changes["api_key"] = ""  # a key is never sent to another service than the one it was entered for
    if "api_key" in changes:
        changes["api_key"] = changes["api_key"].strip()
    config.save(changes)
    return config.public()


@app.get("/api/ai/models")
async def ai_models(me: Admin):
    try:
        return await ai.models()
    except ai.AiError as err:
        raise HTTPException(502, str(err)) from None


@app.post("/api/ai/test")
async def ai_test(me: Admin):
    try:
        await ai.ask("Antworte mit einem Wort.", "Sag Hallo.")
    except ai.AiError as err:
        raise HTTPException(502, str(err)) from None
    return {}


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
