"""Request identity: every request passes through AccessGate below before it reaches the app.

KEEN_AUTH=password (the default): a session cookie from the app's own sign-in page (see logins.py).
KEEN_AUTH=access: a valid Cloudflare Access JWT (Cf-Access-Jwt-Assertion) signed by the team's keys and
issued for this app's audience. Browser logins carry `email`; service tokens carry `common_name` (the
client id). Only identities in KEEN_OWNERS (or the one that claimed the app first) get in: 403 for anyone else.
KEEN_AUTH=off: no sign-in, for development. The app then only answers requests addressed to localhost.
"""
from __future__ import annotations

import logging
import re
import threading
import time

import httpx
import jwt

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from . import config, db

log = logging.getLogger(__name__)
_JWKS: dict = {"keys": None, "fetched": 0.0, "failed": 0.0, "fetching": False}
_JWKS_TTL = 6 * 3600
_JWKS_BACKOFF = 30          # after a failed fetch, don't try again for this long...
_JWKS_BACKOFF_EMPTY = 3     # ...unless there are no keys at all (just started): nothing works until one succeeds
_LEEWAY = 60
_FORCED = 0.0               # when an unknown key id last forced a refresh
_lock = threading.Lock()
_downloaded = threading.Condition(_lock)


def _issuer() -> str:
    return f"https://{config.ACCESS_TEAM}.cloudflareaccess.com"


def _jwks(force: bool = False) -> list[dict]:
    """The team's signing keys. The last good set is kept on any failure; refetches are rate limited. The
    download happens outside the lock and one at a time: other requests go on with the keys we have. With no
    keys at all (the app has just started) there is nothing to go on with, so a request waits for the
    download under way, and a failed one is tried again after a few seconds: a server that starts before its
    network is up must not stay shut for half a minute."""
    with _lock:
        if _JWKS["keys"] is None and _JWKS.get("fetching"):
            _downloaded.wait_for(lambda: not _JWKS.get("fetching"), timeout=12)
        backoff = _JWKS_BACKOFF_EMPTY if _JWKS["keys"] is None else _JWKS_BACKOFF
        stale = _JWKS["keys"] is None or time.time() - _JWKS["fetched"] > _JWKS_TTL or force
        fetch = stale and not _JWKS.get("fetching") and time.time() - _JWKS.get("failed", 0.0) > backoff
        if fetch:
            _JWKS["fetching"] = True
    if fetch:
        try:
            keys = httpx.get(_issuer() + "/cdn-cgi/access/certs", timeout=10).json()["keys"]
            with _lock:
                _JWKS.update(keys=keys, fetched=time.time(), failed=0.0)
        except Exception as exc:
            with _lock:
                _JWKS["failed"] = time.time()
            log.warning("Access JWKS refresh failed: %s", exc)
        finally:
            with _lock:
                _JWKS["fetching"] = False
                _downloaded.notify_all()
    keys = _JWKS["keys"]
    if keys is None:
        raise HTTPException(503, "identity provider unavailable")
    return keys


def prefetch_jwks() -> None:
    """Called at startup (in a thread) so the first request doesn't pay for the fetch. Errors are logged only."""
    if config.AUTH_MODE != "access" or not config.ACCESS_TEAM:
        return
    try:
        _jwks()
    except HTTPException:
        pass


def verify_access_jwt(token: str) -> dict:
    """Returns the claims, or raises 401. A key id we do not know triggers one refresh of the key set, at
    most once a minute and never at the cost of the keys we have: junk tokens must not be able to make
    every request wait on a download."""
    global _FORCED
    for attempt in (0, 1):
        try:
            header = jwt.get_unverified_header(token)
            key = next((k for k in _jwks(force=attempt == 1) if k.get("kid") == header.get("kid")), None)
            if key is None:
                raise jwt.InvalidKeyError("unknown kid")
            return jwt.decode(token, jwt.PyJWK(key).key, algorithms=["RS256"], audience=config.ACCESS_AUD, issuer=_issuer(),
                              leeway=_LEEWAY, options={"require": ["exp", "iat", "aud"]})
        except jwt.InvalidKeyError:
            if attempt == 0 and time.time() - _FORCED > 60:
                _FORCED = time.time()
                continue  # one rate-limited refetch for a rotated key; the old set stays usable meanwhile
            raise HTTPException(401, "unrecognised signing key")
        except jwt.MissingRequiredClaimError as exc:
            raise HTTPException(401, f"invalid identity token: missing {exc.claim}")
        except jwt.ExpiredSignatureError:
            raise HTTPException(401, "session expired")
        except jwt.PyJWTError as exc:
            raise HTTPException(401, f"invalid identity token: {exc.__class__.__name__}")
    raise HTTPException(401, "invalid identity token")


def _log_reject(request: Request, token: str | None, status: int, reason: str) -> None:
    """Claims only, never the token, to data/logs/auth.log."""
    try:
        who = {}
        if token:
            try:
                c = jwt.decode(token, options={"verify_signature": False})
                who = {k: str(c.get(k))[:80] for k in ("aud", "email", "common_name", "iss", "exp", "type") if c.get(k) is not None}
            except Exception as exc:
                who = {"undecodable": exc.__class__.__name__}
        d = config.DATA_DIR / "logs"; d.mkdir(parents=True, exist_ok=True)
        logf = d / "auth.log"
        if logf.exists() and logf.stat().st_size > 1_000_000:  # keep one previous generation, never grow unbounded
            logf.replace(d / "auth.log.1")
        with open(logf, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {status} {reason} path={request.scope.get('path', '')[:200]!r} "
                    f"ua={request.headers.get('user-agent', '')[:80]!r} claims={who}\n")
    except Exception:
        pass


def owners(c) -> set[str]:
    """KEEN_OWNERS from the environment (service-token client ids, fixed emails) plus the login that claimed the app."""
    return set(config.OWNERS) | set(db.get_setting(c, "owners", []))


def is_owner(identity: str) -> bool:
    """True if allowed. The first *browser* login (an email) claims the app when none has yet; after that,
    403. An e-mail address in KEEN_OWNERS fixes the list from the start: nobody can claim the app then.
    (Service-token client ids in KEEN_OWNERS do not close it: they are machines, and a person still has to
    be able to claim the app.)"""
    c = db.conn()
    if identity in owners(c):
        return True
    if "@" not in identity or any("@" in o for o in config.OWNERS):
        return False
    with db.transaction(c):
        if db.get_setting(c, "owners", []):
            return False
        db.set_setting(c, "owners", [identity])
    log.warning("Keen claimed by %s", identity)
    try:
        d = config.DATA_DIR / "logs"; d.mkdir(parents=True, exist_ok=True)
        with open(d / "auth.log", "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} CLAIM owner={identity}\n")
    except Exception:
        pass
    return True


def _resolve(token: str) -> tuple[int, str]:
    """Runs in a worker thread: (403/401, reason) or (200, identity)."""
    claims = verify_access_jwt(token)
    identity = (claims.get("email") or claims.get("common_name") or "").lower()
    if not identity or not is_owner(identity):
        return 403, "not an owner"
    return 200, identity


_LOCAL_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?", re.I)
_PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "via", "cf-connecting-ip")


def _addressed_to_this_machine(request: Request) -> bool:
    """KEEN_AUTH=off: was this request typed into a browser on the machine the app runs on? Judged by the
    Host header as sent (exactly one, a localhost name) and by the absence of any proxy's fingerprints.
    This catches the app being published by accident. It is not a lock: whoever can reach the port can
    write these headers themselves, so `off` stays a mode for your own machine."""
    hosts = request.headers.getlist("host")
    if len(hosts) != 1 or any(h in request.headers for h in _PROXY_HEADERS):
        return False
    return bool(_LOCAL_HOST.fullmatch(hosts[0].strip()))


class AccessGate(BaseHTTPMiddleware):
    """Reject anything without a valid identity. Only the exact routed path /healthz is exempt, plus the
    sign-in page and its two form targets in password mode. Stores the identity on request.state."""

    async def dispatch(self, request: Request, call_next):
        path = request.scope.get("path")      # what the router goes by; request.url is rebuilt from the caller's Host header
        request.state.identity = None
        if path == "/healthz":
            return await call_next(request)
        if config.AUTH_MODE == "off":
            # No sign-in at all, so this mode is for the machine the app runs on. A browser coming through
            # a public name or a proxy is turned away, so switching sign-in off cannot quietly publish the app.
            if not _addressed_to_this_machine(request):
                return JSONResponse({"detail": "sign-in is switched off (KEEN_AUTH=off), so this app only answers on localhost"}, status_code=403)
            return await call_next(request)
        if config.AUTH_MODE == "password":
            from fastapi.responses import RedirectResponse
            from . import logins
            if path in ("/login", "/api/login", "/api/logout"):
                return await call_next(request)
            name = await run_in_threadpool(lambda: logins.session_name(db.conn(), request.cookies.get(logins.COOKIE)))
            if name is None:
                # Only the app's one page is sent to the sign-in page. Every other address gets a plain 401:
                # redirected there, the sign-in page would come back as that script's, photo's or style
                # sheet's "content", and a service worker would save it under that address. (Going by the
                # address, not by Sec-Fetch-Dest: a service worker passing a page load on does not send it.)
                if path != "/" or request.method not in ("GET", "HEAD"):
                    return JSONResponse({"detail": "no identity: sign in at /login"}, status_code=401, headers={"Cache-Control": "no-store"})
                return RedirectResponse("/login", status_code=303, headers={"Cache-Control": "no-store"})
            request.state.identity = logins.identity(name)
            return await call_next(request)
        if not config.ACCESS_AUD or not config.ACCESS_TEAM:
            return JSONResponse({"detail": "this Keen is not set up for logins yet"}, status_code=503)
        token = request.headers.get("cf-access-jwt-assertion") or request.cookies.get("CF_Authorization")
        if not token:
            _log_reject(request, None, 401, "no token")
            return JSONResponse({"detail": "no identity: open this app via https://" + config.PUBLIC_HOST}, status_code=401)
        try:
            status, value = await run_in_threadpool(_resolve, token)
        except HTTPException as exc:
            _log_reject(request, token, exc.status_code, exc.detail)
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        if status != 200:
            _log_reject(request, token, status, value)
            return JSONResponse({"detail": "this app isn't yours"}, status_code=status)
        request.state.identity = value
        return await call_next(request)
