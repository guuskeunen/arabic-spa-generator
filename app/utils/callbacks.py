import json
import ipaddress
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request as UrlRequest, urlopen


class CallbackPermanentError(Exception):
    pass


class CallbackTransientError(Exception):
    pass


def _get_allowed_callback_hosts() -> list[str]:
    value = os.getenv("CALLBACK_URL_ALLOWED_HOSTS", "").strip()
    if not value:
        return []
    return [part.strip().lower() for part in value.split(",") if part.strip()]


def _host_allowed_by_allowlist(hostname: str, allowed_hosts: list[str]) -> bool:
    if not allowed_hosts:
        return True
    host = hostname.lower().strip(".")
    for entry in allowed_hosts:
        candidate = entry.lower().strip(".")
        if not candidate:
            continue
        if candidate.startswith("*."):
            suffix = candidate[2:]
            if host == suffix or host.endswith(f".{suffix}"):
                return True
            continue
        if host == candidate:
            return True
    return False


def is_valid_callback_url(callback_url: str) -> bool:
    parsed = urlparse(callback_url)
    if parsed.scheme != "https":
        return False
    if not parsed.netloc or not parsed.hostname:
        return False

    hostname = parsed.hostname.strip().lower()
    if hostname == "localhost":
        return False

    try:
        ip = ipaddress.ip_address(hostname)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False
    except ValueError:
        pass

    return _host_allowed_by_allowlist(hostname, _get_allowed_callback_hosts())


def post_callback(callback_url: str, payload: dict, *, raise_on_error: bool = False) -> None:
    if not is_valid_callback_url(callback_url):
        msg = f"invalid callback_url={callback_url!r}"
        print(f"callback skipped: {msg}")
        if raise_on_error:
            raise CallbackPermanentError(msg)
        return

    body = json.dumps(payload).encode("utf-8")
    req = UrlRequest(
        callback_url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=10) as resp:
            resp.read()
    except HTTPError as exc:
        if exc.code == 429 or exc.code >= 500:
            wrapped = CallbackTransientError(
                f"callback returned retryable HTTP status {exc.code}"
            )
        else:
            wrapped = CallbackPermanentError(
                f"callback returned non-retryable HTTP status {exc.code}"
            )
        print(f"callback failed: {wrapped}")
        if raise_on_error:
            raise wrapped from exc
    except (URLError, TimeoutError) as exc:
        wrapped = CallbackTransientError(f"callback network error: {exc}")
        print(f"callback failed: {wrapped}")
        if raise_on_error:
            raise wrapped from exc
    except Exception as exc:
        wrapped = CallbackTransientError(f"callback unexpected error: {exc}")
        print(f"callback failed: {wrapped}")
        if raise_on_error:
            raise wrapped from exc
