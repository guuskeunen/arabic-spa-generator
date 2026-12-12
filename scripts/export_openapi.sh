#!/usr/bin/env bash
set -euo pipefail

output_path="${1:-docs/openapi.json}"

poetry run python - "$output_path" <<'PY'
import json
import sys

from app.main import app

output = sys.argv[1]
with open(output, "w", encoding="utf-8") as f:
    json.dump(app.openapi(), f, indent=2)

print(f"Wrote OpenAPI spec to {output}")
PY
