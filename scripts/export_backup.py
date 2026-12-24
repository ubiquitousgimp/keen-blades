"""Consistent SQLite snapshot of keen.db into data/backups. Safe while the app runs; standard library only,
so it can run from cron on the host. The snapshot is a full copy and includes the password hashes.
Usage: KEEN_DATA=/path/to/data python3 scripts/export_backup.py [--keep-days 30]"""
import argparse
import os
import sys
import pathlib
import sqlite3
import tarfile
import tempfile
import time

os.umask(0o077)   # a backup holds everything the database does: owner only
ap = argparse.ArgumentParser()
ap.add_argument("--keep-days", type=int, default=30)
a = ap.parse_args()
data = pathlib.Path(os.environ.get("KEEN_DATA", "./data")).resolve()
out = data / "backups"; out.mkdir(exist_ok=True)
stamp = time.strftime("%Y%m%d-%H%M%S")
dbfile = data / "keen.db"
if not dbfile.is_file():
    sys.exit(f"no database at {dbfile}; nothing backed up")
with tempfile.TemporaryDirectory() as td:
    snap = pathlib.Path(td) / "keen.db"
    src = sqlite3.connect(f"file:{dbfile}?mode=ro", uri=True); dst = sqlite3.connect(str(snap))
    src.backup(dst); src.close()
    check = dst.execute("PRAGMA integrity_check").fetchone()[0]
    dst.close()
    if check != "ok":
        sys.exit(f"integrity_check failed on the snapshot: {check}")
    tgz = out / f"keen-db-{stamp}.tar.gz"
    with tarfile.open(tgz, "w:gz") as t:
        t.add(snap, arcname="keen.db")
print("wrote", tgz, "integrity ok")
cutoff = time.time() - a.keep_days * 86400
for f in out.glob("keen-db-*.tar.gz"):
    if f.stat().st_mtime < cutoff:
        f.unlink(); print("pruned", f.name)
