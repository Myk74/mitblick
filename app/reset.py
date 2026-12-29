"""python -m app.reset NAME: a new temporary password for an account, for whoever runs the container."""
import secrets
import sys

from . import accounts, db

if len(sys.argv) != 2:
    sys.exit("Aufruf: python -m app.reset NAME")
db.open_db()
user = db.one("SELECT id, name FROM users WHERE name=?", sys.argv[1])
if not user:
    sys.exit("Dieses Konto gibt es nicht. Vorhanden: " + (", ".join(u["name"] for u in db.rows("SELECT name FROM users")) or "keines"))
password = secrets.token_urlsafe(9)
accounts.set_password(user["id"], password, True)
print(f"Vorläufiges Passwort für {user['name']}: {password}")
