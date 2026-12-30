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

# Apply database migrations automatically during Vercel build when DATABASE_URL is configured
if [ -n "${DATABASE_URL:-}" ]; then
    echo "Applying Django database migrations..."
    "$VENV_DIR/bin/python" manage.py migrate --noinput
    "$VENV_DIR/bin/python" manage.py seed_demo --localize-existing
fi

# Collect static assets into staticfiles/ for @vercel/static-build
SECRET_KEY="${SECRET_KEY:-collectstatic-build-only-placeholder-key}" \
DATABASE_URL="${DATABASE_URL:-sqlite:///:memory:}" \
AWS_STORAGE_BUCKET_NAME="${AWS_STORAGE_BUCKET_NAME:-collectstatic-build-only}" \
"$VENV_DIR/bin/python" manage.py collectstatic --noinput --clear
