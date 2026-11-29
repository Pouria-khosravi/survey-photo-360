#!/usr/bin/env bash
# One command: virtual environment with Pillow, then the server on http://127.0.0.1:4180
set -euo pipefail
cd "$(dirname "$0")"
pick_python() {
  # newest Python >= 3.10 on PATH (macOS often still has 3.8 as python3)
  for c in "${PYTHON:-}" python3.13 python3.12 python3.11 python3.10 python3; do
    [ -n "$c" ] && command -v "$c" >/dev/null 2>&1 || continue
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then echo "$c"; return; fi
  done
  echo "Python 3.10 or newer is needed (found: $(python3 --version 2>&1))." >&2; exit 1
}
PY="$(pick_python)"
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q --disable-pip-version-check -r requirements.txt
exec .venv/bin/python run.py "$@"
