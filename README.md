# Keen

Find your blade. Keen runs a tournament between double-edge razor blades, for one person, on your own server.
Each time you shave it tells you which blade to load, asks a one-tap question about your skin the next time
you open it, and walks a single-elimination bracket down to a champion.

It ships with a 29-variety sampler (240 blades) and a photo of each packet. It is a small FastAPI server with
a SQLite database and a no-build web app (Preact) that installs to a phone's home screen. One process, one
database file. No account system to run, no telemetry, and it never contacts another server on its own.

## How it works

- **Two ways to run it**, chosen on first launch (you can switch until the bracket is built):
  - **Straight to the bracket**: all 29 blades enter a 32-slot bracket (seeds 1 to 3 skip round one). The
    starting order comes from community rankings (`seed/ranking.json`, sources in
    [docs/ranking-sources.md](docs/ranking-sources.md)) and you can reorder it by drag and drop before
    building. Every 5-pack can go the distance: 5 rounds, 5 blades. 56 shaves.
  - **Sampler first**: shave with every blade once and rate it, slot each into your own running order, then
    build a Sweet Sixteen (or a full 32) from that order.
- **A matchup is two shaves**, higher seed first. Keen asks for the winner once the second blade's skin check
  is in, or 12 hours after that shave.
- **Skin checks** are asked 12 hours after a shave, on the next open, one card at a time. "Later" keeps them
  quiet for 6 hours. The badge on Today always shows what is waiting, and any shave can be edited from History.
- **Nothing is calendar based.** Everything keys off "a shave was logged" and "the app was opened". Skip a
  week and nothing breaks.
- Scores run 0 to 100 (weights in `app/config.py`). A blade is tagged "Irritates" once two or more skin
  checks average 2.5 or worse. Blades remaining per variety are counted down and editable. CSV and JSON
  export are under More.

## Quick start (Docker)

```bash
git clone https://github.com/ubiquitousgimp/keen-blades.git
cd keen-blades
cp compose.example.yaml compose.yaml
docker compose up -d
docker compose logs -f
```

The first start builds a virtualenv in `./data/venv`, which takes about a minute and needs internet. Wait
for the line `Uvicorn running on http://0.0.0.0:8000`, then press Ctrl-C to leave the log.

Nobody can sign in yet. That is on purpose: there is no default account and no sign-up page. Make a login:

```bash
docker compose exec keen /data/venv/bin/python scripts/manage_logins.py add alex
```

It asks for a password (10 characters or more), twice. Open <http://localhost:8000> and sign in.

## Quick start (without Docker)

Needs Python 3.12.

```bash
python3.12 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements.lock
.venv/bin/python scripts/manage_logins.py add alex
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 5
```

Data goes to `./data` unless `KEEN_DATA` says otherwise. Database migrations run at every start.

## Your own blades

`seed/blades.json` is the blade list and it fills an **empty** database on first start. To run Keen with
different blades, edit it before the first start (or delete `data/keen.db` and start again): one entry per
variety with `slug`, `brand` and `name`, and optionally `origin`, `pack_size`, `packs`, `notes` and
`wcs_item` (the shop's item number, shown as "WCS #" on the blade's page). Put a photo at
`web/img/blades/<slug>.webp` (16:9 works best). `seed/ranking.json` is the starting order, a list of slugs,
best first. The opening screen's "29 varieties, 240 blades" text and the bracket sizes (16 or 32) are
written for the bundled sampler.

After the first start, the number of blades you own and the notes for each variety are edited in the app.

## Who can get in

`KEEN_AUTH` decides. There is no open default.

| `KEEN_AUTH` | What it is | Use it for |
|---|---|---|
| `password` (default) | The app's own sign-in page. Logins are made on the server with `scripts/manage_logins.py`. There is no sign-up page and no default account. | Most installs |
| `access` | [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/policies/access/) in front of a Cloudflare Tunnel. The app checks Cloudflare's signed token on every request. | A public hostname without running your own TLS |
| `off` | No sign-in at all. | Development on your own machine, never a server |

### Password sign-in

```bash
python scripts/manage_logins.py add NAME        # new login, or a new password for an existing one
python scripts/manage_logins.py list
python scripts/manage_logins.py signout NAME    # end all of NAME's sessions
python scripts/manage_logins.py remove NAME     # the blades, shaves and bracket stay
```

With Docker, put `docker compose exec keen /data/venv/bin/` in front of `python`.

- Keen keeps one tournament. Everyone with a login sees and edits the same one, so make logins only for
  yourself.
- Passwords are stored as salted scrypt hashes. A session is a signed, HttpOnly cookie that lasts
  `KEEN_SESSION_DAYS` (default 30). Changing a password ends that login's sessions, including a sign-in
  with the old password that was under way at that moment.
- Five wrong passwords for one name pause that name for 15 minutes. A browser that has signed in as that
  name before keeps its own count, and one of the few sign-in checks that run at a time is kept free for
  such browsers. So a stranger guessing at your name, or flooding the sign-in page, cannot lock your own
  phone out. A browser that has never signed in can be kept waiting by such a flood.
- "Sign out" under More forgets the session on that device, and what the app had saved there for offline
  use. It does not end a copy of the cookie held elsewhere: for that, and to end every session (a lost
  phone), run `manage_logins.py signout NAME` or change the password. That device then gets nothing more
  from the server, and drops what it had saved the next time it reaches the server. Until then (offline) it
  can still show the last state it saved.
- The signing key is `data/session.key`. Delete it to sign everyone out at once; a new one is made.
- **Put HTTPS in front of it** for anything beyond your own machine. A password should not cross a network
  in the clear, and phones only install the app over HTTPS. Options:
  [Tailscale Serve](https://tailscale.com/kb/1312/serve) (`tailscale serve --bg 8000`, reachable by your own
  devices only), or a reverse proxy with a certificate such as [Caddy](https://caddyserver.com/).
- Set `KEEN_PUBLIC_HOST` to the name you type in the browser. Requests for other host names are refused.
- The proxy must pass the original `Host` header and set `X-Forwarded-Proto`. Caddy and Tailscale Serve do
  both by themselves. nginx needs `proxy_set_header Host $host;` and
  `proxy_set_header X-Forwarded-Proto $scheme;`. Without the first, sign-in is refused. Without the second
  it still works, and the cookie is still marked for HTTPS only, but set it anyway.
- Over HTTPS the app sends `Strict-Transport-Security` for a year. Browsers apply that to the whole host
  name, so other things served over plain http on the same name (on other ports) stop opening in a browser
  that has visited Keen. Give Keen a host name of its own if that matters to you.
- Keep the app's own port reachable only by the proxy (the example compose file binds it to loopback). The
  app trusts `X-Forwarded-Proto` from whatever connects to that port.

**What has been tested.** Password sign-in has been tested in a browser over plain http on the machine the
app runs on, from a fresh clone with the Docker steps above. It has not been tested behind a reverse proxy
or over HTTPS. Cloudflare Access mode is covered by the automated tests only in this version. If either
gives you trouble, please open an issue.

### No sign-in (`off`)

For trying the app or working on it, on the machine it runs on. It refuses requests that are not addressed
to `localhost` or that carry a proxy's headers, which catches most ways of publishing it by accident. That
is a guard, not a lock: a proxy that adds no headers of its own looks like a local browser, and whoever can
reach the port can get in. The app will not start in this mode unless `KEEN_NO_SIGNIN_OK=yes` is also set.

### Cloudflare Access

Create a tunnel that forwards your hostname to `http://localhost:8000`, and an Access application for that
hostname with a policy listing the e-mail addresses allowed in. Then set `KEEN_AUTH=access`,
`KEEN_ACCESS_TEAM`, `KEEN_ACCESS_AUD` (the application's audience tag) and `KEEN_PUBLIC_HOST`. Until both
the team and the audience tag are set, the app answers 503 to everything.

Keen is for one person, so in this mode it also keeps its own short list of owners. With no e-mail address
in `KEEN_OWNERS`, the first person to sign in through Access claims the app and everyone else gets 403; more
addresses can be added under More. Put your e-mail address in `KEEN_OWNERS` to fix the list from the start:
then nobody can claim the app. An Access service token is let in by adding its client id there; client ids
alone do not close the claim.

Do not make a single path public at Access ("bypass" for one file). Access matches it as a prefix, and
encoded path tricks can then reach every other file. `tests/public_surface_check.sh` checks an installation
for this from the outside.

## Settings

All by environment variable.

| Variable | Meaning |
|---|---|
| `KEEN_DATA` | folder for `keen.db`, `session.key`, `backups/`, `logs/` (default `./data`) |
| `KEEN_AUTH` | `password` (default), `access` or `off` |
| `KEEN_NO_SIGNIN_OK` | must be `yes` for `KEEN_AUTH=off` to start |
| `KEEN_PUBLIC_HOST` | host name you type in the browser (default `localhost`) |
| `KEEN_BIND_HOST` | one extra host name to answer to, for a health probe that uses another address |
| `KEEN_SESSION_DAYS` | how long a password sign-in lasts (default 30) |
| `KEEN_ACCESS_TEAM`, `KEEN_ACCESS_AUD` | Cloudflare Access team name and audience tag |
| `KEEN_OWNERS` | Cloudflare Access only: comma-separated e-mail addresses or service-token client ids allowed in |
| `KEEN_IRRITATION_DELAY_H` | hours after a shave before the skin check is asked (default 12) |
| `KEEN_REPROMPT_GAP_H` | hours a skin check stays quiet after "Later" (default 6) |

## Security notes

- Every address except `/healthz` (and, with password sign-in, the sign-in page and its form) needs a valid
  sign-in, static files and photos included. `/healthz` answers `{"ok": true}` and nothing else.
- Everything that changes data must come from the app's own pages: requests from other sites are refused.
  Pages are served with a content security policy that allows no inline scripts and nothing from elsewhere.
- Addresses with `..`, doubled slashes, or encoded slashes and dots are refused outright.
- Everyone with a login is trusted equally. There are no roles.
- The JSON and CSV exports under More hold your shave log and notes, and no sign-in data. Backups made with
  `scripts/export_backup.py` are full copies of the database and do contain the password hashes: store them
  like the database itself. The database, the session key and backups are created readable by their owner
  only.
- A copy of the whole `data/` folder holds the database and `session.key` together. Whoever has both can
  make a valid session cookie without knowing any password, so treat such a copy as a key to the app. If one
  gets out, delete `data/session.key` on the server and change the passwords.
- Whether a login name exists is not a secret the app can keep perfectly: wrong tries are counted the same
  for real and made-up names, but a long enough flood of sign-in attempts could tell them apart.
- The container runs as root inside Docker, with the source mounted read-only.

How to report a security problem: if this repository has **Report a vulnerability** under its **Security and
quality** tab on GitHub, use that, which sends a private report. Please do not put details in a public issue.

## Backups

```bash
KEEN_DATA=/path/to/data python3 scripts/export_backup.py --keep-days 30
```

writes a checked snapshot of the database to `data/backups/` and is safe while the app runs (standard
library only, so it can run from cron on the host). Back up the `data/` folder except `data/venv`.

## Development

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q          # backend; uses temporary folders
node tests/api_reauth_test.mjs         # what the page does when a sign-in ends
KEEN_DATA=$(mktemp -d) KEEN_AUTH=off KEEN_NO_SIGNIN_OK=yes .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- No build step. `web/` is served as it is; the server stamps asset addresses with a content hash at
  start-up, so restart after an edit.
- `app/migrations/NNN_*.sql` run in order at start and are recorded. Add a new numbered file; never edit one
  that has been applied.
- Dependencies install from `requirements.lock` with hashes. After changing `requirements.txt`, run
  `uv pip compile requirements.txt --universal --generate-hashes -o requirements.lock`.
- `app/auth.py` is the gate every request passes; `app/logins.py` is the password sign-in.
- `tests/public_surface_check.sh --password http://localhost:8000` asks a running installation for
  everything it should not hand to a signed-out stranger.

```
app/        FastAPI server: main.py (API and pages), tournament.py (phases, seeding, bracket, prompts),
            bracket.py (seed maths), scoring.py, auth.py, logins.py, db.py, migrations/
web/        the web app (Preact + htm, no build), service worker, vendor/ (htm-preact, SortableJS),
            img/blades/ (packet photos), icons/
seed/       blades.json (the sampler), ranking.json (starting order)
scripts/    manage_logins.py, export_backup.py
deploy/     container start script
docs/       where the starting order comes from
tests/
```

## License

MIT: see `LICENSE`. The two bundled third-party files keep their own licences: see
`THIRD_PARTY_NOTICES.md` and `LICENSE-APACHE-2.0.txt`. Blade brand names belong to their owners; Keen is not
affiliated with any of them.
