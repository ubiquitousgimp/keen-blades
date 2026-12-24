"""Runtime configuration from environment variables, with neutral defaults."""
from __future__ import annotations

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("KEEN_DATA", "./data")).resolve()
DB_PATH = DATA_DIR / "keen.db"
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
SEED_PATH = Path(__file__).resolve().parent.parent / "seed" / "blades.json"

# Who gets in. There is no open default: until one of these is set up, nobody can use the app.
# "password": the app's own sign-in page; logins are made on the server with scripts/manage_logins.py.
# "access":   a valid Cloudflare Access JWT on every request (a public hostname behind Cloudflare Access).
# "off":      no sign-in at all, for development on your own machine. Answers on localhost only.
AUTH_MODE = os.environ.get("KEEN_AUTH", "password").strip().lower()
if AUTH_MODE not in ("password", "access", "off"):
    raise SystemExit('KEEN_AUTH must be "password", "access" or "off"')
if AUTH_MODE == "off" and os.environ.get("KEEN_NO_SIGNIN_OK", "") != "yes":
    # The localhost check in auth.py cannot see a proxy that does not announce itself, so switching sign-in
    # off takes a second, deliberate setting wherever the app is started from.
    raise SystemExit("KEEN_AUTH=off switches sign-in off: anyone who can reach this port can read and change everything.\n"
                     "It is for development on your own machine. If that is what this is, also set KEEN_NO_SIGNIN_OK=yes.")
SESSION_DAYS = int(os.environ.get("KEEN_SESSION_DAYS", "30"))   # how long a password sign-in lasts
ACCESS_TEAM = os.environ.get("KEEN_ACCESS_TEAM", "")      # <team>.cloudflareaccess.com
ACCESS_AUD = os.environ.get("KEEN_ACCESS_AUD", "")
PUBLIC_HOST = os.environ.get("KEEN_PUBLIC_HOST", "localhost")   # the host name people type in the browser
BIND_HOST = os.environ.get("KEEN_BIND_HOST", "")          # extra Host a health probe uses (e.g. a docker bridge address)
# Cloudflare Access only: identities (e-mail addresses and/or service-token client ids) allowed in. Empty:
# the first browser login claims the app and is stored in settings; everyone else gets 403.
OWNERS = [s.strip().lower() for s in os.environ.get("KEEN_OWNERS", "").split(",") if s.strip()]

# --- Tournament & prompt timing -------------------------------------------------------------------
IRRITATION_DELAY_H = float(os.environ.get("KEEN_IRRITATION_DELAY_H", "12"))   # ask about skin this long after a shave
REPROMPT_GAP_H = float(os.environ.get("KEEN_REPROMPT_GAP_H", "6"))             # after "Later", stay quiet this long

# --- Scoring (one object, tweak here) -------------------------------------------------------------
WEIGHTS = {"closeness": 0.30, "comfort": 0.30, "smoothness": 0.20, "sharpness": 0.10, "passes": 0.10}
NICK_PENALTY = 5          # points per nick
NICK_PENALTY_MAX = 20     # cap on the nick deduction
IRRITATES_AVG = 2.5       # mean irritation at/above this tags the blade "Irritates"
IRRITATES_MIN_SAMPLES = 2 # ...but only once this many irritation ratings exist (one bad day isn't a verdict)
