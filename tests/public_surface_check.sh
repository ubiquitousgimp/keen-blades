#!/bin/bash
# What can someone who is NOT signed in read? Run from any network, no login needed:
#   tests/public_surface_check.sh --password http://localhost:8000                   # the app's own sign-in
#   tests/public_surface_check.sh https://keen.example.com                          # behind Cloudflare Access
#   tests/public_surface_check.sh --origin http://127.0.0.1:8000 keen.example.com    # on the server, past the proxy
#
# Rule: a signed-out request gets nothing from the app. Through the login proxy (Cloudflare Access) every
# answer must be the login redirect or an error. Straight at the app's own port (--origin, with the public
# host name it expects) only /healthz may answer. Exits 1 if anything else returns content.
#
# Why this exists: a login proxy and the app behind it can read the same address differently. One app made
# a single path public at the proxy and thereby exposed every file through /public-path/..%2F<file>: the
# proxy matched the path as written, the server decoded %2F and resolved the "..". This app has no public
# path and checks the login token itself on every route, so these requests should be refused twice.
# Run it after any change to the login proxy, the tunnel, app/auth.py or app/main.py.
# With the app's own sign-in (KEEN_AUTH=password) put --password first: then /login and /healthz are
# expected to answer, and still nothing else.
set -u
ORIGIN=""; HOSTHDR=""; OWN_SIGNIN=""
if [ "${1:-}" = "--password" ]; then OWN_SIGNIN=1; shift; fi      # KEEN_AUTH=password: /login and /healthz answer
if [ "${1:-}" = "--origin" ]; then ORIGIN="${2:?address of the app port}"; HOSTHDR="${3:?public host name}"; shift 3; fi
if [ -n "$ORIGIN" ]; then TARGETS=("$ORIGIN"); elif [ $# -gt 0 ]; then TARGETS=("$@"); else sed -n '2,4p' "$0"; exit 2; fi
TMP=$(mktemp); trap 'rm -f "$TMP"' EXIT
bad=0; n=0

check() {  # check <base> <path> <open|closed>
  local base="$1" path="$2" allowed="$3" code verdict=ok
  if [ -n "$HOSTHDR" ]; then
    code=$(curl -sS --path-as-is --max-time 20 -H "Host: $HOSTHDR" -o "$TMP" -w '%{http_code}' "$base$path" 2>/dev/null) || code=ERR
  else
    code=$(curl -sS --path-as-is --max-time 20 -o "$TMP" -w '%{http_code}' "$base$path" 2>/dev/null) || code=ERR
  fi
  n=$((n + 1))
  case "$code" in
    200|206) [ "$allowed" = open ] || verdict="LEAK ($code, $(wc -c < "$TMP" | tr -d ' ') bytes: $(head -c 60 "$TMP" | tr -d '\n\r'))" ;;
    ERR|000) verdict="NO ANSWER (cannot tell)" ;;
    *) [ "$allowed" = open ] && verdict="BROKEN (expected an answer, got $code)" ;;
  esac
  [ "$verdict" = ok ] || { bad=$((bad + 1)); printf '%s %-52s %s  %s\n' "$base" "$path" "$code" "$verdict"; }
}

# Real things in the app. One per kind: shell, script, style, icon, photo, API, downloads, docs.
FILES=(index.html sw.js js/app.js js/api.js styles.css manifest.webmanifest icons/icon-192.png
       vendor/htm-preact-standalone.module.js img/blades/astra-platinum.webp
       api/me api/state api/blades api/blades/1 api/shaves 'api/shaves?limit=5' api/rankings api/seeding api/tournament
       api/export.json api/export.csv api/docs api/openapi.json)

for base in "${TARGETS[@]}"; do
  # The app lets /healthz through without a token (the container health probe); the proxy does not.
  hz=closed; [ -n "$ORIGIN$OWN_SIGNIN" ] && hz=open
  check "$base" /healthz "$hz"
  [ -n "$OWN_SIGNIN" ] && check "$base" /login open

  for p in / '/?x=1' // /login/..%2findex.html '/login;x' /login/ /login/x /api/login /api/login/..%2fstate /api/logout; do check "$base" "$p" closed; done
  for f in "${FILES[@]}"; do
    check "$base" "/$f" closed
    for pre in '//' '/./' '/x/../' '/%2e/' '/;x/' '/%2f'; do check "$base" "$pre$f" closed; done
  done
  for p in /HEALTHZ /healthz/ /healthz/x '/healthz;x' /healthz%20 /healthz%00 /healthz.json /healthzz /Index.html /SW.JS /API/me; do
    # Upper-case and decorated spellings: none is the exempt path, so none may answer (not even at the origin).
    check "$base" "$p" closed
  done

  # Dressing another path up as "under" one that the app, or the proxy itself, treats specially.
  for f in '' index.html js/app.js api/state api/export.json healthz; do
    for special in /healthz /login /api/login /api/logout /cdn-cgi /cdn-cgi/access/certs /.well-known/acme-challenge /robots.txt; do
      for trick in '/..%2f' '/..%2F' '/%2e%2e%2f' '/%2E%2E%2F' '/.%2e%2f' '/x%2f..%2f..%2f' '%2f..%2f' '/../' '/%2e%2e/' \
                   '/..%5c' '/..\' '\..\' '/..%252f' '/..;/' ';/../' '/%2f..%2f' '//..%2f' '/..%c0%af' '/..%ef%bc%8f'; do
        check "$base" "$special$trick$f" closed
      done
    done
  done

  # Out of the web folder altogether.
  for p in '/..%2f..%2fdata/keen.db' '/..%2fapp/config.py' '/%2e%2e/%2e%2e/etc/passwd' '/img/..%2fkeen.db' '/img/..%2f..%2fetc%2fpasswd' \
           '/img/%2e%2e/keen.db' '/icons/..%2f..%2frequirements.txt' '/.git/config' '/.env' '/data/keen.db' '/keen.db' '/data/session.key' '/session.key'; do
    check "$base" "$p" closed
  done
done

if [ "$bad" = 0 ]; then echo "OK: $n signed-out requests, none returned any content."; else echo "FAILED: $bad of $n requests returned something they should not."; exit 1; fi
