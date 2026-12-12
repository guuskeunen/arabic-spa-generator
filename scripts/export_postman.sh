#!/usr/bin/env bash
set -euo pipefail

openapi_path="${1:-docs/openapi.json}"
output_dir="${2:-docs/postman}"

poetry run python - "$openapi_path" "$output_dir" <<'PY'
import json
import os
import re
import sys
from copy import deepcopy

openapi_path = sys.argv[1]
out_dir = sys.argv[2]

with open(openapi_path, "r", encoding="utf-8") as f:
    spec = json.load(f)

components = spec.get("components", {})
schemas = components.get("schemas", {})


def resolve_ref(node):
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if not ref:
        return node
    if not ref.startswith("#/components/schemas/"):
        return node
    name = ref.rsplit("/", 1)[-1]
    return schemas.get(name, node)


def first_example(schema):
    schema = resolve_ref(schema)
    if not isinstance(schema, dict):
        return None
    examples = schema.get("examples")
    if isinstance(examples, list) and examples:
        return deepcopy(examples[0])
    if "example" in schema:
        return deepcopy(schema["example"])
    return None


def fallback_value(prop_name, prop_schema):
    prop_schema = resolve_ref(prop_schema)
    ptype = prop_schema.get("type")
    if ptype == "string":
        defaults = {
            "customer_id": "{{customer_id}}",
            "template_id": "{{template_id}}",
            "template_name": "{{template_name_renamed}}",
            "template_filename": "{{template_filename}}",
            "segment_tag": "{{segment_tag}}",
        }
        return defaults.get(prop_name, f"<{prop_name}>")
    if ptype == "integer":
        return 1
    if ptype == "number":
        return 1
    if ptype == "boolean":
        return False
    if ptype == "array":
        item_schema = resolve_ref(prop_schema.get("items", {}))
        item_example = first_example(item_schema)
        if item_example is not None:
            return [item_example]
        return []
    if ptype == "object":
        return {}
    return None


def build_example_from_schema(schema):
    schema = resolve_ref(schema)
    example = first_example(schema)
    if example is not None:
        return example

    if schema.get("type") == "object":
        obj = {}
        required = set(schema.get("required", []))
        properties = schema.get("properties", {})
        for name, prop_schema in properties.items():
            if name in required:
                val = build_example_from_schema(prop_schema)
                if val is None:
                    val = fallback_value(name, prop_schema)
                obj[name] = val
        return obj
    return None


def pm_url(path, query_params):
    variable_aliases = {
        "file_id": "generated_file_id",
    }

    def _path_var(match):
        raw = match.group(1)
        alias = variable_aliases.get(raw, raw)
        return "{{" + alias + "}}"

    converted = re.sub(r"\{([^{}]+)\}", _path_var, path)
    if not query_params:
        return f"{{{{base_url}}}}{converted}"
    parts = []
    for param in query_params:
        name = param["name"]
        alias = variable_aliases.get(name, name)
        default = f"{{{{{alias}}}}}" if name in {
            "customer_id",
            "segment_tag",
            "template_id",
            "file_id",
            "job_id",
        } else f"<{name}>"
        parts.append(f"{name}={default}")
    return f"{{{{base_url}}}}{converted}?{'&'.join(parts)}"


def folder_name(path):
    if path == "/health":
        return "Health"
    if path.startswith("/templates"):
        return "Templates"
    if path.startswith("/generate-spa"):
        return "Generate SPA"
    if path.startswith("/generated"):
        return "Generated Files"
    return "Misc"


def capture_tests(method, path):
    lines = ["pm.test('Status is 200', function () { pm.response.to.have.status(200); });"]
    lines.append("const json = pm.response.json();")

    if method == "post" and path == "/templates":
        lines.extend(
            [
                "if (json.template_id) pm.collectionVariables.set('template_id', json.template_id);",
                "if (json.upload_url) pm.collectionVariables.set('template_upload_url', json.upload_url);",
                "if (json.upload_headers && (json.upload_headers['Content-Type'] || json.upload_headers['content-type'])) {",
                "  pm.collectionVariables.set('template_content_type', json.upload_headers['Content-Type'] || json.upload_headers['content-type']);",
                "}",
            ]
        )
    elif method == "get" and path == "/templates":
        lines.extend(
            [
                "if (json.templates && json.templates.length && json.templates[0].template_id) {",
                "  pm.collectionVariables.set('template_id', json.templates[0].template_id);",
                "}",
            ]
        )
    elif method == "get" and path == "/templates/{customer_id}/{template_id}":
        lines.append("if (json.url) pm.collectionVariables.set('template_download_url', json.url);")
    elif method == "get" and path == "/templates/{customer_id}/{template_id}/preview":
        lines.append("if (json.preview_url) pm.collectionVariables.set('template_preview_url', json.preview_url);")
    elif method == "patch" and path == "/templates/{customer_id}/{template_id}":
        lines.append("if (json.template_id) pm.collectionVariables.set('template_id', json.template_id);")
    elif method == "put" and path == "/templates/{customer_id}/{template_id}":
        lines.extend(
            [
                "if (json.upload_url) pm.collectionVariables.set('template_upload_url', json.upload_url);",
                "if (json.upload_headers && (json.upload_headers['Content-Type'] || json.upload_headers['content-type'])) {",
                "  pm.collectionVariables.set('template_content_type', json.upload_headers['Content-Type'] || json.upload_headers['content-type']);",
                "}",
            ]
        )
    elif method == "post" and path == "/generate-spa":
        lines.append("if (json.job_id) pm.collectionVariables.set('job_id', json.job_id);")
    elif method == "get" and path == "/generated":
        lines.extend(
            [
                "if (json.files && json.files.length && json.files[0].file_id) {",
                "  pm.collectionVariables.set('generated_file_id', json.files[0].file_id);",
                "}",
            ]
        )
    elif method == "get" and path == "/generated/{customer_id}/{file_id}":
        lines.append("if (json.url) pm.collectionVariables.set('generated_download_url', json.url);")

    return [
        {
            "listen": "test",
            "script": {
                "type": "text/javascript",
                "exec": lines,
            },
        }
    ]


method_rank = {"get": 0, "post": 1, "patch": 2, "put": 3, "delete": 4}
folders = {"Health": [], "Templates": [], "Generate SPA": [], "Generated Files": [], "Misc": []}

for path in sorted(spec.get("paths", {}).keys()):
    path_item = spec["paths"][path]
    methods = [m for m in path_item.keys() if m in method_rank]
    methods.sort(key=lambda m: method_rank[m])

    for method in methods:
        op = path_item[method]
        query_params = [p for p in op.get("parameters", []) if p.get("in") == "query"]
        summary = op.get("summary") or f"{method.upper()} {path}"

        req = {
            "method": method.upper(),
            "url": pm_url(path, query_params),
        }

        if op.get("security", [{"APIKeyHeader": []}]) == []:
            req["auth"] = {"type": "noauth"}

        headers = []
        request_body = op.get("requestBody", {})
        content = request_body.get("content", {})
        app_json = content.get("application/json")
        if app_json:
            headers.append({"key": "Content-Type", "value": "application/json"})
            schema = app_json.get("schema", {})
            body_example = build_example_from_schema(schema)
            if body_example is None:
                body_example = {}
            req["body"] = {
                "mode": "raw",
                "raw": json.dumps(body_example, indent=2, ensure_ascii=False),
            }

        if headers:
            req["header"] = headers

        item = {
            "name": f"{method.upper()} {path}",
            "request": req,
            "event": capture_tests(method, path),
        }

        if op.get("description"):
            item["request"]["description"] = op["description"]
        elif summary:
            item["request"]["description"] = summary

        folders[folder_name(path)].append(item)

# Helper requests for the multi-step template upload flow (presigned S3 URL).
templates = folders["Templates"]
upload_helper = {
    "name": "PUT {{template_upload_url}} (Upload template binary to S3)",
    "request": {
        "auth": {"type": "noauth"},
        "method": "PUT",
        "header": [{"key": "Content-Type", "value": "{{template_content_type}}"}],
        "body": {"mode": "file", "file": {"src": ""}},
        "url": "{{template_upload_url}}",
        "description": "Choose a local file in Body > file before sending.",
    },
}

update_helper = {
    "name": "PUT {{template_upload_url}} (Upload updated template binary)",
    "request": {
        "auth": {"type": "noauth"},
        "method": "PUT",
        "header": [{"key": "Content-Type", "value": "{{template_content_type}}"}],
        "body": {"mode": "file", "file": {"src": ""}},
        "url": "{{template_upload_url}}",
    },
}

# Insert upload helper after POST /templates, and update helper after PUT /templates/{...}.
for i, item in enumerate(list(templates)):
    if item["name"] == "POST /templates":
        templates.insert(i + 1, upload_helper)
        break
for i, item in enumerate(list(templates)):
    if item["name"] == "PUT /templates/{customer_id}/{template_id}":
        templates.insert(i + 1, update_helper)
        break

collection = {
    "info": {
        "name": "Arabic SPA Generator API",
        "description": "Auto-generated from docs/openapi.json. Includes helper upload calls for template presigned URLs.",
        "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
    },
    "auth": {
        "type": "apikey",
        "apikey": [
            {"key": "key", "value": "x-api-key", "type": "string"},
            {"key": "value", "value": "{{api_key}}", "type": "string"},
            {"key": "in", "value": "header", "type": "string"},
        ],
    },
    "event": [
        {
            "listen": "prerequest",
            "script": {
                "type": "text/javascript",
                "exec": ["pm.request.headers.upsert({ key: 'Accept', value: 'application/json' });"],
            },
        }
    ],
    "variable": [
        {"key": "base_url", "value": "https://<api-id>.execute-api.<region>.amazonaws.com/dev"},
        {"key": "api_key", "value": "<YOUR_API_KEY>"},
        {"key": "customer_id", "value": "00Dxx0000000000AAA"},
        {"key": "segment_tag", "value": "sales_team_a"},
        {"key": "template_filename", "value": "arabic_dld_template.pdf"},
        {"key": "template_id", "value": ""},
        {"key": "template_upload_url", "value": ""},
        {"key": "template_content_type", "value": "application/pdf"},
        {"key": "template_name_renamed", "value": "arabic_dld_template_v2.pdf"},
        {"key": "job_id", "value": ""},
        {"key": "generated_file_id", "value": ""},
        {"key": "template_download_url", "value": ""},
        {"key": "template_preview_url", "value": ""},
        {"key": "generated_download_url", "value": ""},
    ],
    "item": [],
}

for name in ["Health", "Templates", "Generate SPA", "Generated Files", "Misc"]:
    if folders[name]:
        collection["item"].append({"name": name, "item": folders[name]})


def make_environment(name, base_url, api_key):
    def env_var(key, value):
        return {"key": key, "value": value, "type": "default", "enabled": True}

    env_ids = {
        "Arabic SPA Generator - Dev": "cf6b07a7-72e2-4f8c-b922-83bf0db7d7a1",
        "Arabic SPA Generator - Staging": "f749920e-0bc0-4f0d-81fc-1c59656db2a3",
    }

    return {
        "id": env_ids.get(name, "00000000-0000-4000-8000-000000000000"),
        "name": name,
        "values": [
            env_var("base_url", base_url),
            env_var("api_key", api_key),
            env_var("customer_id", "00Dxx0000000000AAA"),
            env_var("segment_tag", "sales_team_a"),
            env_var("template_filename", "arabic_dld_template.pdf"),
            env_var("template_id", ""),
            env_var("template_upload_url", ""),
            env_var("template_content_type", "application/pdf"),
            env_var("template_name_renamed", "arabic_dld_template_v2.pdf"),
            env_var("job_id", ""),
            env_var("generated_file_id", ""),
            env_var("template_download_url", ""),
            env_var("template_preview_url", ""),
            env_var("generated_download_url", ""),
        ],
        "_postman_variable_scope": "environment",
        "_postman_exported_at": "2026-04-17T00:00:00.000Z",
        "_postman_exported_using": "scripts/export_postman.sh",
    }

os.makedirs(out_dir, exist_ok=True)
outputs = {
    os.path.join(out_dir, "collection.json"): collection,
    os.path.join(out_dir, "environment_dev.json"): make_environment(
        "Arabic SPA Generator - Dev",
        "https://<api-id>.execute-api.<region>.amazonaws.com/dev",
        "<DEV_API_KEY>",
    ),
    os.path.join(out_dir, "environment_staging.json"): make_environment(
        "Arabic SPA Generator - Staging",
        "https://<api-id>.execute-api.<region>.amazonaws.com/staging",
        "<STAGING_API_KEY>",
    ),
}

for path, payload in outputs.items():
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"Wrote {path}")
PY
