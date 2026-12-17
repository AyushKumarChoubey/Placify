#!/usr/bin/env bash
# One-command local demo for Placify (SQLite, no Docker, no Redis needed).
# Usage: ./run_local.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
LOCAL="$ROOT/.local"
VENV="${VENV:-$ROOT/venv}"
mkdir -p "$LOCAL"

# 1) Python environment (created on first run)
if [ ! -x "$VENV/bin/python" ]; then
  echo ">> Creating virtual environment..."
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q -r "$ROOT/requirements.txt"
fi

# 2) Local-only secrets, generated once and kept in .local/ (git-ignored).
#    KEK_V1 must stay the same between runs or saved resumes can't be decrypted.
[ -f "$LOCAL/kek" ]    || "$VENV/bin/python" -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())" > "$LOCAL/kek"
[ -f "$LOCAL/secret" ] || "$VENV/bin/python" -c "import secrets;print(secrets.token_urlsafe(48))" > "$LOCAL/secret"

export PYTHONPATH="$ROOT"
export DATABASE_URL="sqlite:///$LOCAL/placify.sqlite3"
export KEK_V1="$(cat "$LOCAL/kek")"
export SECRET_KEY="$(cat "$LOCAL/secret")"
export REDIS_ENABLED=false          # in-memory rate limiting
export API_URL="http://127.0.0.1:8000"

# 3) Database schema + demo accounts
cd "$ROOT"
"$VENV/bin/alembic" upgrade head
"$VENV/bin/python" -m backend.scripts.seed_demo

# 4) Start API (background) and Streamlit (foreground)
cd "$LOCAL"
"$VENV/bin/uvicorn" backend.main:app --app-dir "$ROOT" --host 127.0.0.1 --port 8000 &
API_PID=$!
trap 'kill $API_PID 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do curl -s http://127.0.0.1:8000/health >/dev/null 2>&1 && break; sleep 1; done

echo ""
echo "  App:       http://127.0.0.1:8501"
echo "  API docs:  http://127.0.0.1:8000/docs"
echo "  Logins:    recruiter@placify.demo / seeker@placify.demo   (password: Demo@12345)"
echo ""
"$VENV/bin/streamlit" run "$ROOT/frontend/app.py" --server.address 127.0.0.1 --server.port 8501
