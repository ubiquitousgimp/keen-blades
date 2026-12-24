"""Built-in sign-in (KEEN_AUTH=password): names and passwords kept in this app's own database.

People are added on the server with scripts/manage_logins.py; there is no sign-up page and no default
account, so a fresh install lets nobody in until its owner has made a login. Passwords are stored as
scrypt hashes. A session is a signed cookie: nothing is kept per session on the server, and changing a
password (or `manage_logins.py signout`) ends every session of that person.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time

from . import config

COOKIE = "keen_session"
DEVICE = "keen_device"              # marks a browser that has signed in before; see bucket()
MIN_LENGTH = 10
MAX_LENGTH = 256                       # a cap, so nobody can make the server hash megabytes
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")
_N, _R, _P = 2 ** 15, 8, 1             # scrypt cost: about 32 MB and tens of milliseconds per check
_KEY: dict = {"path": None, "key": None, "stamp": None}


def clean_name(name: str) -> str | None:
    name = (name or "").strip().lower()
    return name if NAME.fullmatch(name) else None


def identity(name: str) -> str:
    """How a login is known to the rest of the app (the same place a verified e-mail address goes)."""
    return f"{name}@local"


# --- passwords ---------------------------------------------------------------------------------------

def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=128 * n * r * 2 + 1024 * 1024, dklen=32)


def hash_password(password: str) -> str:
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError(f"a password needs {MIN_LENGTH} to {MAX_LENGTH} characters")
    salt = secrets.token_bytes(16)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(_scrypt(password, salt, _N, _R, _P))}"


def check_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, want = stored.split("$")
        if kind != "scrypt" or len(password) > MAX_LENGTH:
            return False
        got = _scrypt(password, _unb64(salt), int(n), int(r), int(p))
        return hmac.compare_digest(got, _unb64(want))
    except (ValueError, TypeError):
        return False


_DUMMY = hash_password("x" * MIN_LENGTH)   # checked for names that do not exist, so both cases take as long


# --- too many wrong guesses --------------------------------------------------------------------------
# A try is reserved before its password is hashed and settled afterwards, so a burst of requests sent
# together is counted like the same requests sent one by one. Hashing is slow and memory-hungry on purpose,
# so only a few run at once: a flood gets "busy" answers, not the server's memory.

WINDOW = 15 * 60
PER_NAME = 5          # wrong passwords for one name within WINDOW before that name is paused
HASHES_AT_ONCE = 4    # about 32 MB each
KEPT_FOR_KNOWN = 1    # of those, kept free for browsers that have signed in here before (see bucket())
GHOSTS_MAX = 50_000   # made-up names remembered at once; hashing speed keeps a sweep well under this
_lock = threading.Lock()
_key_lock = threading.Lock()
_failures: dict[str, list[float]] = {}     # names that exist: never dropped early
_ghosts: dict[str, list[float]] = {}       # names that do not: counted the same, dropped once their tries are old
_ghosts_swept = 0.0
_pending: dict[str, int] = {}
_hashing = 0


def bucket(name: str, device: str | None = None) -> str:
    """What wrong tries are counted against: the name, or for a browser that has signed in as that name
    before (it holds a signed device cookie) that name on that browser. A stranger hammering a name can
    therefore pause strangers' tries at it, but not the tries of the owner's own phone."""
    name = name or "?"
    try:
        version, rest = (device or "").split(".", 1)
        who, ident, sig = rest.rsplit(".", 2)
        if version == "d1" and who == name and len(device) < 200 and hmac.compare_digest(sig, _sign(f"device:{who}.{ident}")):
            return f"{name}|{ident}"
    except (ValueError, TypeError):      # TypeError: a cookie with non-ASCII text in it
        pass
    return name


def known(key: str) -> bool:
    """True for a bucket() of a browser that holds a valid device cookie."""
    return "|" in key


def new_device(name: str) -> str:
    ident = secrets.token_hex(8)
    return f"d1.{name}.{ident}.{_sign(f'device:{name}.{ident}')}"


def begin(key: str) -> tuple[str, int]:
    """Reserve one try for this bucket: ("ok", 0), ("wait", seconds) or ("busy", seconds). After "ok" the
    caller must call finish()."""
    global _hashing
    now = time.time()
    with _lock:
        mine = _failures.get(key) or _ghosts.get(key) or []
        mine[:] = [t for t in mine if now - t < WINDOW]
        if len(mine) + _pending.get(key, 0) >= PER_NAME:
            return "wait", (int(WINDOW - (now - mine[0])) + 1) if mine else 5
        # A flood of made-up sign-ins can fill the hashing slots, so one is kept back for browsers that
        # have signed in here before: strangers cannot answer "busy" to the owner's own phone.
        if _hashing >= HASHES_AT_ONCE - (0 if known(key) else KEPT_FOR_KNOWN):
            return "busy", 2
        _pending[key] = _pending.get(key, 0) + 1
        _hashing += 1
    return "ok", 0


def _release(key: str) -> None:
    global _hashing
    _hashing = max(0, _hashing - 1)
    left = _pending.get(key, 1) - 1
    if left > 0:
        _pending[key] = left
    else:
        _pending.pop(key, None)


def cancel(key: str) -> None:
    """Give back a try that begin() reserved but that never reached a password check (a database error)."""
    with _lock:
        _release(key)


def finish(key: str, ok: bool, exists: bool) -> None:
    global _ghosts_swept
    now = time.time()
    with _lock:
        _release(key)
        if ok:
            _failures.pop(key, None)
            return
        if not exists and len(_ghosts) > 2000 and now - _ghosts_swept > 60:
            # A sweep over made-up names must not grow this without limit. Only tries that are too old to
            # count go, so a made-up name stays paused exactly as long as a real one would.
            _ghosts_swept = now
            for k in [k for k, v in _ghosts.items() if not v or now - v[-1] >= WINDOW]:
                del _ghosts[k]
        if not exists and len(_ghosts) >= GHOSTS_MAX:
            _ghosts.clear()
        (_failures if exists else _ghosts).setdefault(key, []).append(now)


def forget_failures() -> None:
    """For tests."""
    global _hashing, _ghosts_swept
    with _lock:
        _failures.clear(); _ghosts.clear(); _pending.clear(); _hashing = 0; _ghosts_swept = 0.0


def sign_in(conn: sqlite3.Connection, name: str, password: str, key: str) -> tuple[str, int] | None:
    """(the login's name, its session number) if the password is right, else None. Only after begin(key)
    said "ok". The session number comes from the same row as the hash that was checked: if the password is
    changed while this runs, the cookie made from the answer is already dead."""
    row = None
    ok = False
    try:
        name = clean_name(name) or ""
        row = conn.execute("SELECT name, password_hash, session_epoch FROM logins WHERE name = ?", (name,)).fetchone() if name else None
        ok = check_password(password or "", row["password_hash"] if row else _DUMMY) and row is not None
    finally:
        finish(key, ok, row is not None)
    return (row["name"], row["session_epoch"]) if ok else None


# --- sessions ----------------------------------------------------------------------------------------

def _stamp(path) -> tuple | None:
    try:
        st = os.stat(path)
        return st.st_ino, st.st_mtime_ns, st.st_size
    except FileNotFoundError:
        return None


def _key() -> bytes:
    """The secret that signs session cookies: made on first use, kept in the data folder, never exported.
    The file is looked at on every use, so deleting or replacing it signs everyone out at once."""
    path = config.DATA_DIR / "session.key"
    stamp = _stamp(path)
    if _KEY["path"] != path or _KEY["key"] is None or stamp is None or _KEY["stamp"] != stamp:
        with _key_lock:
            if stamp is None:
                # Written in full under another name and then linked into place: a second thread or process
                # either sees the whole key or no file, and only one of them wins the name.
                config.DATA_DIR.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(f".session.key.{os.getpid()}.{secrets.token_hex(4)}")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                try:
                    with os.fdopen(fd, "wb") as f:
                        f.write(secrets.token_bytes(32))
                    try:
                        os.link(tmp, path)
                    except FileExistsError:
                        pass
                    except OSError:
                        # A disk with no hard links (FAT, exFAT, some network shares): claim the name itself.
                        try:
                            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                                f.write(tmp.read_bytes())
                        except FileExistsError:
                            pass
                finally:
                    os.unlink(tmp)
            key = path.read_bytes()
            if len(key) < 32:
                raise RuntimeError(f"{path} is damaged: delete it (everyone signs in again)")
            _KEY.update(path=path, key=key, stamp=_stamp(path))
    return _KEY["key"]


def _sign(body: str) -> str:
    return _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())


def new_session(name: str, epoch: int) -> str:
    """A session cookie for a login, from what sign_in() returned."""
    body = f"v1.{name}.{epoch}.{int(time.time())}"
    return f"{body}.{_sign(body)}"


def epoch_of(conn: sqlite3.Connection, name: str) -> int | None:
    row = conn.execute("SELECT session_epoch FROM logins WHERE name = ?", (name,)).fetchone()
    return row["session_epoch"] if row else None


def session_name(conn: sqlite3.Connection, token: str | None) -> str | None:
    """The login a session cookie belongs to, or None if it is missing, forged, too old, or ended."""
    if not token or len(token) > 300:
        return None
    try:
        body, sig = token.rsplit(".", 1)
        version, rest = body.split(".", 1)
        name, epoch, issued = rest.rsplit(".", 2)
        if version != "v1" or not hmac.compare_digest(sig, _sign(body)):
            return None
        if not 0 <= time.time() - int(issued) < config.SESSION_DAYS * 86400:
            return None
        row = conn.execute("SELECT name, session_epoch FROM logins WHERE name = ?", (name,)).fetchone()
        return row["name"] if row and row["session_epoch"] == int(epoch) else None
    except (ValueError, TypeError):
        return None


# --- managing logins (scripts/manage_logins.py) --------------------------------------------------------

def set_password(conn: sqlite3.Connection, name: str, password: str) -> str:
    """Create the login, or change its password and end its sessions. Returns 'added' or 'changed'."""
    clean = clean_name(name)
    if clean is None:
        raise ValueError("a name is 1 to 32 of: a-z 0-9 . _ - (starting with a letter or digit)")
    hashed = hash_password(password)
    if conn.execute("SELECT 1 FROM logins WHERE name = ?", (clean,)).fetchone():
        conn.execute("UPDATE logins SET password_hash = ?, session_epoch = ? WHERE name = ?", (hashed, _epoch(), clean))
        return "changed"
    conn.execute("INSERT INTO logins (name, password_hash, session_epoch) VALUES (?, ?, ?)", (clean, hashed, _epoch()))
    return "added"


def _epoch() -> int:
    """Sessions carry this number. It is random, never a counter: a login that is removed and made again
    under the same name must not bring the old one's cookies back to life."""
    return secrets.randbits(53) + 1


def sign_out_everywhere(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("UPDATE logins SET session_epoch = ? WHERE name = ?", (_epoch(), clean_name(name) or "")).rowcount > 0


def remove(conn: sqlite3.Connection, name: str) -> bool:
    """Delete the login. The blades, shaves and bracket are the app's, not the login's, and stay."""
    clean = clean_name(name) or ""
    return conn.execute("DELETE FROM logins WHERE name = ?", (clean,)).rowcount > 0


def count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM logins").fetchone()[0]


# --- the sign-in page ----------------------------------------------------------------------------------

def page(message: str = "", name: str = "", none_yet: bool = False) -> str:
    """A page with no scripts and nothing loaded from elsewhere: it is the one page shown to strangers."""
    from html import escape
    app = "Keen"
    note = f'<p class="err" role="alert">{escape(message)}</p>' if message else ""
    if none_yet:
        note += ('<p class="hint">Nobody can sign in yet. On the server, run '
                 "<code>python scripts/manage_logins.py add yourname</code> (see the README).</p>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex"><meta name="color-scheme" content="dark"><meta name="theme-color" content="#0b1f27">
<title>Sign in · {app}</title><link rel="icon" href="data:,">
<style>
  body {{ margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 16px;
         font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; background: #0b1f27; color: #e8f0f2; }}
  form {{ width: 100%; max-width: 20rem; }}
  h1 {{ font-size: 1.5rem; margin: 0 0 1rem; }}
  label {{ display: block; margin: .75rem 0 .25rem; font-weight: 600; }}
  input {{ width: 100%; box-sizing: border-box; font: inherit; padding: .6rem .7rem; border: 1px solid #4d7380; border-radius: 12px; background: #102a34; color: #e8f0f2; min-height: 44px; }}
  button {{ margin-top: 1.25rem; width: 100%; font: inherit; font-weight: 700; padding: .7rem; border: 0; border-radius: 14px; background: #3fbfb4; color: #062320; min-height: 48px; cursor: pointer; }}
  input:focus-visible, button:focus-visible {{ outline: 2px solid #3fbfb4; outline-offset: 2px; }}
  .err {{ color: #e86a5c; font-weight: 600; }} .hint {{ color: #8fa8b0; font-size: .9rem; }}
  code {{ font-size: .85em; overflow-wrap: anywhere; }}
</style></head>
<body><form method="post" action="/api/login">
  <h1>Sign in to {app}</h1>{note}
  <label for="name">Name</label><input id="name" name="name" value="{escape(name)}" autocomplete="username" autocapitalize="none" spellcheck="false" required autofocus>
  <label for="password">Password</label><input id="password" name="password" type="password" autocomplete="current-password" required>
  <button type="submit">Sign in</button>
</form></body></html>"""
