-- Built-in sign-in (KEEN_AUTH=password): one row per person who may log in. Managed with
-- scripts/manage_logins.py. Changing session_epoch signs that person out everywhere.
CREATE TABLE logins (
  name TEXT PRIMARY KEY COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  session_epoch INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
