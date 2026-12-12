#!/usr/bin/env bash

# Usage:
#   set -a; source examples/<name>.env; set +a   # API, API_KEY, CUSTOMER_ID, SEGMENT_TAG
#   FILE="templates/realestate_simple.html"
#   FILENAME="$(basename "$FILE")"

set -euo pipefail

tmp_resp_file="$(mktemp)"
http_code="$(
  curl -sS -o "$tmp_resp_file" -w "%{http_code}" -X POST "$API/templates" \
    -H "x-api-key: $API_KEY" \
    -H "Content-Type: application/json" \
    -d "{\"customer_id\":\"$CUSTOMER_ID\",\"segment_tag\":\"$SEGMENT_TAG\",\"template_filename\":\"$FILENAME\"}"
)"
resp="$(cat "$tmp_resp_file")"
rm -f "$tmp_resp_file"

if [[ "$http_code" -lt 200 || "$http_code" -ge 300 ]]; then
  echo "Presign failed (HTTP $http_code):"
  echo "$resp" | jq . 2>/dev/null || echo "$resp"
  exit 1
fi

if [[ "$(jq -r 'has("upload_url") and has("upload_fields") and has("template_id")' <<<"$resp")" != "true" ]]; then
  echo "Presign response missing required fields:"
  echo "$resp" | jq . 2>/dev/null || echo "$resp"
  exit 1
fi

template_id="$(jq -r '.template_id' <<<"$resp")"
upload_url="$(jq -r '.upload_url' <<<"$resp")"
content_type="$(jq -r '.upload_fields["Content-Type"] // "application/octet-stream"' <<<"$resp")"

form_args=()
while IFS=$'\t' read -r k v; do
  form_args+=(-F "$k=$v")
done < <(jq -r '.upload_fields | to_entries[] | "\(.key)\t\(.value)"' <<<"$resp")

curl -sS -X POST "$upload_url" "${form_args[@]:-}" \
  -F "file=@$FILE;type=$content_type"

echo "Uploaded template_id=$template_id"

# Optional: check validation status
curl -sS -X GET "$API/templates/$CUSTOMER_ID/$template_id/status" \
  -H "x-api-key: $API_KEY" | jq .
