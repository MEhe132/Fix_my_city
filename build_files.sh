#!/usr/bin/env bash
set -euo pipefail

VENV_DIR="${TMPDIR:-/tmp}/fix_my_city_build_venv"

if command -v uv >/dev/null 2>&1; then
    uv venv --clear "$VENV_DIR"
    uv pip install --link-mode=copy --python "$VENV_DIR/bin/python" -r requirements.txt
else
    python3 -m venv --clear "$VENV_DIR"
    "$VENV_DIR/bin/python" -m pip install --upgrade pip
    "$VENV_DIR/bin/python" -m pip install -r requirements.txt
fi

# Scoped fallback env vars apply ONLY to this build-time collectstatic command
# (runtime checks in fix_my_city/settings.py remain strictly enforced on wsgi.py).
SECRET_KEY="${SECRET_KEY:-collectstatic-build-only-placeholder-key}" \
DATABASE_URL="${DATABASE_URL:-sqlite:///:memory:}" \
AWS_STORAGE_BUCKET_NAME="${AWS_STORAGE_BUCKET_NAME:-collectstatic-build-only}" \
"$VENV_DIR/bin/python" manage.py collectstatic --noinput --clear
