#!/bin/sh
# Keen container entrypoint for the stock python:3.12-slim image (no image build needed). Keeps a virtualenv
# on the persistent /data volume and rebuilds it only when requirements.lock changes (built beside the old
# one and swapped on success).
set -eu
umask 077   # the data folder holds the shave log, password hashes and the session key: owner only
if [ "${KEEN_AUTH:-password}" = "off" ] && [ "${KEEN_NO_SIGNIN_OK:-}" != "yes" ]; then
  echo "[entrypoint] KEEN_AUTH=off means NO sign-in: anyone who can reach this port gets in." >&2
  echo "[entrypoint] It is for development on your own machine. If that is what this is, also set KEEN_NO_SIGNIN_OK=yes." >&2
  exit 1
fi
SRC=${KEEN_SRC:-/src}
DATA=${KEEN_DATA:-/data}
VENV="$DATA/venv"
STAMP="$VENV/.requirements.sha256"
REQ="$SRC/requirements.lock"
WANT=$(cat "$REQ" | sha256sum | cut -d' ' -f1)-$(python -c 'import sys; print(sys.version.split()[0])')
mkdir -p "$DATA" "$DATA/logs"

if [ ! -x "$VENV/bin/python" ] || [ "$(cat "$STAMP" 2>/dev/null || true)" != "$WANT" ]; then
  echo "[entrypoint] (re)building venv at $VENV"
  rm -rf "$VENV.new"
  # Every step is inside the condition: under set -e a PyPI hiccup must fall through to "keep the old venv",
  # not kill the script before it gets there.
  if python -m venv "$VENV.new" \
     && "$VENV.new/bin/pip" install --quiet --no-cache-dir --upgrade "pip<26" "uv<0.11" \
     && "$VENV.new/bin/uv" pip install --quiet --python "$VENV.new/bin/python" --require-hashes -r "$REQ"; then
    rm -rf "$VENV.old"; [ -d "$VENV" ] && mv "$VENV" "$VENV.old"; mv "$VENV.new" "$VENV"; rm -rf "$VENV.old"
    echo "$WANT" > "$STAMP"
  else
    echo "[entrypoint] venv build FAILED; keeping the previous venv" >&2
    rm -rf "$VENV.new"
  fi
fi
if [ ! -x "$VENV/bin/python" ]; then
  echo "[entrypoint] no usable venv yet (first start and PyPI unreachable?); retrying in 60 s" >&2
  sleep 60; exit 1
fi

cd "$SRC"
exec "$VENV/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 5
