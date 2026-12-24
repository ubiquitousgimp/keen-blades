"""SQLite: one connection per thread, WAL, numbered migrations, JSON settings."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

_local = threading.local()


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def connect(path=None) -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(path or config.DB_PATH), check_same_thread=False, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=5000")
    return c


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None or getattr(_local, "path", None) != str(config.DB_PATH):
        c = _local.conn = connect()
        _local.path = str(config.DB_PATH)
    return c


@contextmanager
def transaction(c: sqlite3.Connection):
    if c.in_transaction:  # nested use: join the outer transaction
        yield c
        return
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        try:
            c.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise


def snapshot(c: sqlite3.Connection, label: str) -> str | None:
    """Consistent copy of the live database into data/backups (used before migrations). None if the DB is new."""
    if not config.DB_PATH.exists() or not c.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]:
        return None
    out = config.DATA_DIR / "backups"; out.mkdir(parents=True, exist_ok=True)
    dest = out / f"keen-{label}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.db"
    dst = sqlite3.connect(str(dest))
    c.backup(dst); dst.close()
    return str(dest)


def migrate(c: sqlite3.Connection) -> list[str]:
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    done = {r[0] for r in c.execute("SELECT name FROM schema_migrations")}
    pending = [f for f in sorted(config.MIGRATIONS_DIR.glob("*.sql")) if f.name not in done]
    if pending and done:  # an existing database is about to change shape: keep a copy first
        snapshot(c, "pre-" + pending[0].name.split("_")[0])
    applied = []
    for f in pending:
        if f.name in done:
            continue
        # Foreign keys must be OFF for the script (a table rebuild would otherwise cascade-delete children), and
        # PRAGMA foreign_keys is a no-op inside a transaction, so it is toggled outside the BEGIN/COMMIT.
        c.execute("PRAGMA foreign_keys=OFF")
        try:
            c.executescript("BEGIN;\n" + f.read_text() + f"\nINSERT INTO schema_migrations VALUES ('{f.name}', '{now_iso()}');")
            bad = c.execute("PRAGMA foreign_key_check").fetchall()
            if bad:
                raise RuntimeError(f"migration {f.name} leaves dangling foreign keys: {bad[:5]}")
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        finally:
            c.execute("PRAGMA foreign_keys=ON")
        applied.append(f.name)
    return applied


def get_setting(c: sqlite3.Connection, key: str, default=None):
    row = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_setting(c: sqlite3.Connection, key: str, value) -> None:
    c.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
              (key, json.dumps(value)))


def seed_blades(c: sqlite3.Connection) -> int:
    """Insert the blade list on first start. Existing rows are never touched (inventory is editable in the app).
    Only slug, brand and name are required per entry."""
    if c.execute("SELECT COUNT(*) FROM blades").fetchone()[0]:
        return 0
    rows = json.loads(config.SEED_PATH.read_text())
    with transaction(c):
        for b in rows:
            c.execute(
                "INSERT INTO blades (slug, brand, name, origin, wcs_item, pack_size, packs, blades_owned, image, notes) "
                "VALUES (:slug, :brand, :name, :origin, :wcs_item, :pack_size, :packs, :blades_owned, :image, :notes)",
                {"origin": "", "wcs_item": "", "pack_size": 5, "packs": 1, **b, "blades_owned": b.get("pack_size", 5) * b.get("packs", 1),
                 "image": f"/img/blades/{b['slug']}.webp", "notes": b.get("notes", "")},
            )
    return len(rows)
