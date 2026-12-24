#!/usr/bin/env python3
"""Who may sign in when KEEN_AUTH=password. Run it on the server, with the same KEEN_DATA as the app:

    python scripts/manage_logins.py add NAME        # asks for a password; for an existing name, changes it
    python scripts/manage_logins.py list
    python scripts/manage_logins.py signout NAME    # ends every session of NAME
    python scripts/manage_logins.py remove NAME     # blades, shaves and the bracket stay in the app

With Docker:  docker compose exec keen /data/venv/bin/python scripts/manage_logins.py add NAME

The password is typed at a prompt (or piped in on one line), never given on the command line, where
other users of the machine could read it. It works while the app is running.
"""
from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

os.umask(0o077)     # what this writes holds the shave log and password hashes: owner only
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import db, logins  # noqa: E402


def read_password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass(f"Password ({logins.MIN_LENGTH} characters or more): ")
    if getpass.getpass("Again: ") != first:
        sys.exit("the two did not match; nothing changed")
    return first


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] not in ("add", "list", "signout", "remove") or (args[0] != "list" and len(args) != 2):
        print(__doc__)
        return 2
    conn = db.connect()
    db.migrate(conn)
    if args[0] == "list":
        rows = conn.execute("SELECT name, created_at FROM logins ORDER BY name").fetchall()
        for r in rows:
            print(f"{r['name']:<24} made {r['created_at'][:10]}")
        if not rows:
            print("no logins yet: nobody can sign in")
        return 0
    name = args[1]
    if args[0] == "add":
        if logins.clean_name(name) is None:
            sys.exit("a name is 1 to 32 of: a-z 0-9 . _ -  (starting with a letter or digit)")
        try:
            print(f"{logins.clean_name(name)}: {logins.set_password(conn, name, read_password())}")
        except ValueError as exc:
            sys.exit(f"{exc}; nothing changed")
        return 0
    done = logins.sign_out_everywhere(conn, name) if args[0] == "signout" else logins.remove(conn, name)
    print(f"{name}: {'done' if done else 'no such login'}")
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())
