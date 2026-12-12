import hashlib
import json
import os
import secrets
from functools import lru_cache
from typing import Any

import boto3
from fastapi import HTTPException, Request, Security
from fastapi.security.api_key import APIKeyHeader
from botocore.exceptions import BotoCoreError, ClientError

from app.constants_http import (
    HTTP_STATUS_FORBIDDEN,
    HTTP_STATUS_SERVER_ERROR,
    HTTP_STATUS_UNAUTHORIZED,
)
from app.services.aws import get_aws_region
from app.utils.salesforce import normalize_salesforce_customer_id

api_key_header = APIKeyHeader(
    name="x-api-key",
    auto_error=False,
    description=(
        "API key required. Environment-bound policy applies: keys with env=dev "
        "only work on /dev stage, env=staging only work on /staging stage, and "
        "keys with env=prod only work on /prod stage."
    ),
)

STAGE_ENVS = ("dev", "staging", "prod")


def _to_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple, set)):
        out: list[str] = []
        for part in value:
            if part is None:
                continue
            text = str(part).strip()
            if text:
                out.append(text)
        return out
    return []


def _normalize_path(path: str) -> str:
    for stage_env in STAGE_ENVS:
        stage_prefix = f"/{stage_env}/"
        if path.startswith(stage_prefix):
            return "/" + path[len(stage_prefix) :]
    if path in tuple(f"/{stage_env}" for stage_env in STAGE_ENVS):
        return "/"
    return path


def _extract_stage_env_from_path(path: str) -> str | None:
    for stage_env in STAGE_ENVS:
        if path == f"/{stage_env}" or path.startswith(f"/{stage_env}/"):
            return stage_env
    return None


def _extract_stage_env(request: Request) -> str | None:
    aws_event = request.scope.get("aws.event")
    if isinstance(aws_event, dict):
        stage = (
            aws_event.get("requestContext", {}).get("stage")
            if isinstance(aws_event.get("requestContext"), dict)
            else None
        )
        if isinstance(stage, str):
            normalized = stage.strip().lower()
            if normalized in STAGE_ENVS:
                return normalized

    root_path = request.scope.get("root_path")
    if isinstance(root_path, str):
        env_from_root = _extract_stage_env_from_path(root_path)
        if env_from_root:
            return env_from_root

    return _extract_stage_env_from_path(request.url.path)


def _extract_customer_ids(request: Request) -> set[str]:
    candidates: set[str] = set()
    path_customer = request.path_params.get("customer_id")
    query_customer = request.query_params.get("customer_id")
    if path_customer:
        candidates.add(path_customer)
    if query_customer:
        candidates.add(query_customer)

    body = getattr(request.state, "_cached_json_body", None)
    if isinstance(body, dict):
        body_customer = body.get("customer_id")
        if body_customer:
            candidates.add(str(body_customer))

    normalized: set[str] = set()
    for candidate in candidates:
        try:
            normalized.add(normalize_salesforce_customer_id(candidate))
        except ValueError:
            continue
    return normalized


@lru_cache(maxsize=1)
def _get_dynamodb_table():
    table_name = os.getenv("API_KEY_DDB_TABLE", "").strip()
    if not table_name:
        return None
    region = get_aws_region()
    dynamodb = boto3.resource("dynamodb", region_name=region)
    return dynamodb.Table(table_name)


def _lookup_policy_in_dynamodb(api_key: str) -> dict[str, Any] | None:
    table = _get_dynamodb_table()
    if table is None:
        return None

    key_attr = os.getenv("API_KEY_DDB_PARTITION_KEY", "api_key").strip() or "api_key"
    key_mode = os.getenv("API_KEY_DDB_KEY_MODE", "raw").strip().lower()
    if key_mode == "sha256":
        lookup_key = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    else:
        lookup_key = api_key

    try:
        response = table.get_item(Key={key_attr: lookup_key}, ConsistentRead=True)
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=HTTP_STATUS_SERVER_ERROR,
            detail="failed to query API key policy",
        ) from exc
    return response.get("Item")


def _get_policy_for_api_key(api_key: str, request_env: str | None) -> dict[str, Any]:
    has_dynamodb_policy_store = _get_dynamodb_table() is not None
    item = _lookup_policy_in_dynamodb(api_key)
    if item is not None:
        status = str(item.get("status", "active")).lower()
        if status != "active":
            raise HTTPException(
                status_code=HTTP_STATUS_UNAUTHORIZED,
                detail="API key is inactive",
            )
        return {
            "env": str(item.get("env", "")).strip().lower(),
            "allowed_customer_ids": _to_string_list(item.get("allowed_customer_ids")),
            "allowed_paths": _to_string_list(item.get("allowed_paths")),
        }

    if has_dynamodb_policy_store:
        raise HTTPException(
            status_code=HTTP_STATUS_UNAUTHORIZED,
            detail="invalid API key",
        )

    if request_env in {"staging", "prod"}:
        raise HTTPException(
            status_code=HTTP_STATUS_SERVER_ERROR,
            detail=(
                "API_KEY fallback is disabled for staging/prod; "
                "configure API_KEY_DDB_TABLE with key policies"
            ),
        )

    static_api_key = os.getenv("API_KEY")
    if static_api_key and secrets.compare_digest(api_key, static_api_key):
        return {"env": "", "allowed_customer_ids": ["*"], "allowed_paths": ["*"]}

    raise HTTPException(
        status_code=HTTP_STATUS_UNAUTHORIZED,
        detail="invalid API key",
    )


def _is_path_allowed(request_path: str, allowed_paths: list[str]) -> bool:
    if not allowed_paths or "*" in allowed_paths:
        return True
    normalized_path = _normalize_path(request_path)
    for prefix in allowed_paths:
        pref = prefix.strip()
        if not pref:
            continue
        if not pref.startswith("/"):
            pref = f"/{pref}"
        if normalized_path == pref or normalized_path.startswith(f"{pref}/"):
            return True
    return False


async def authorize_api_key_request(
    request: Request, api_key: str | None = Security(api_key_header)
) -> None:
    api_key = (api_key or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=HTTP_STATUS_UNAUTHORIZED,
            detail="x-api-key header is required",
        )

    if request.method in {"POST", "PUT", "PATCH"}:
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type.lower():
            try:
                request.state._cached_json_body = await request.json()
            except json.JSONDecodeError:
                request.state._cached_json_body = None

    request_env = _extract_stage_env(request)
    policy = _get_policy_for_api_key(api_key, request_env)
    policy_env = str(policy.get("env", "")).strip().lower()
    if request_env:
        if not policy_env:
            raise HTTPException(
                status_code=HTTP_STATUS_FORBIDDEN,
                detail="API key policy missing env; expected dev, staging, or prod",
            )
        if policy_env not in ("*", request_env):
            raise HTTPException(
                status_code=HTTP_STATUS_FORBIDDEN,
                detail="API key is not allowed for this environment",
            )

    allowed_paths = policy.get("allowed_paths", [])
    if not _is_path_allowed(request.url.path, allowed_paths):
        raise HTTPException(
            status_code=HTTP_STATUS_FORBIDDEN,
            detail="API key is not allowed to access this endpoint",
        )

    allowed_customer_ids = set(policy.get("allowed_customer_ids", []))
    if not allowed_customer_ids or "*" in allowed_customer_ids:
        return

    request_customer_ids = _extract_customer_ids(request)
    if not request_customer_ids:
        return
    if request_customer_ids.issubset(allowed_customer_ids):
        return

    raise HTTPException(
        status_code=HTTP_STATUS_FORBIDDEN,
        detail="API key is not allowed for requested customer_id",
    )
