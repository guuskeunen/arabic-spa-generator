#!/usr/bin/env bash
# run.sh - Start FastAPI development server

set -a
source .env
set +a

poetry run uvicorn app.main:app \
  --reload \
  --host 0.0.0.0 \
  --port 8000
