"""Accounts: who may come in, with which password, and for how long a browser stays signed in."""
import hashlib
import hmac
import secrets
import threading
import time

from . import db

STAY_MS = 30 * 86_400_000  # a browser not used for this long has to sign in again
TRIES, PAUSE_S = 5, 60  # after so many wrong passwords in a row a name has to wait
MIN_PASSWORD = 10
_failed: dict[str, tuple[int, float]] = {}
_hashing = threading.Semaphore(2)  # each needs 32 MB; a flood of sign-ins must not fill the memory


def _scrypt(password: str, salt: bytes) -> bytes:
    with _hashing:
        return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 << 20)


def hashed(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${_scrypt(password, salt).hex()}"


def fits(password: str, stored: str) -> bool:
    salt, _, value = stored.partition("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(value))


_nobody = "00" * 16 + "$" + "00" * 64  # checked for an unknown name, so that the answer takes as long


def waiting(name: str) -> bool:
    count, at = _failed.get(name.casefold(), (0, 0.0))
    return count >= TRIES and time.monotonic() - at < PAUSE_S


def missed(name: str) -> None:
    if len(_failed) > 5000:
        for key in [k for k, (_, at) in _failed.items() if time.monotonic() - at > PAUSE_S]:
            del _failed[key]
    _failed[name.casefold()] = (_failed.get(name.casefold(), (0, 0.0))[0] + 1, time.monotonic())


def check(name: str, password: str) -> dict | None:
    user = db.one("SELECT * FROM users WHERE name=?", name)
    if not fits(password, user["password"] if user else _nobody) or not user:
        missed(name)
        return None
    _failed.pop(name.casefold(), None)
    return user


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def sign_in(uid: int) -> str:
    db.run("DELETE FROM sessions WHERE until<?", db.now_ms())
    token = secrets.token_urlsafe(32)
    db.run("INSERT INTO sessions(token,user_id,until) VALUES(?,?,?)", _key(token), uid, db.now_ms() + STAY_MS)
    return token


def who(token: str) -> dict | None:
    if not token:
        return None
    now = db.now_ms()
    user = db.one("SELECT u.id, u.name, u.admin, u.must_change, s.until FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.until>?", _key(token), now)
    if user and user["until"] < now + STAY_MS - 86_400_000:
        db.run("UPDATE sessions SET until=? WHERE token=?", now + STAY_MS, _key(token))
    return user


def sign_out(token: str) -> None:
    db.run("DELETE FROM sessions WHERE token=?", _key(token))


def set_password(uid: int, password: str, must_change: bool) -> None:
    """Also signs the account out everywhere."""
    db.run("UPDATE users SET password=?, must_change=? WHERE id=?", hashed(password), int(must_change), uid)
    db.run("DELETE FROM sessions WHERE user_id=?", uid)


def first(name: str, password: str) -> int | None:
    """The first account runs the house and gets everything stored before there were accounts. None if there is one already."""
    value = hashed(password)
    with db.lock:
        if db.one("SELECT 1 FROM users"):
            return None
        uid = db.run("INSERT INTO users(name,password,admin,created_at,settings) VALUES(?,?,1,?,?)", name, value, db.now_ms(), db.dump(db.personal(None)))
        for table in ("meetings", "topics", "files", "asks"):
            db.run(f"UPDATE {table} SET user_id=? WHERE user_id IS NULL", uid)
        return uid
