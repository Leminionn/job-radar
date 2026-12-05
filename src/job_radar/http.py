from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from urllib.parse import urlsplit


class FetchError(RuntimeError):
    pass


MAX_BOARD_RESPONSE_BYTES = 20_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _host_allowed(hostname: str | None, allowed_hosts: set[str]) -> bool:
    if not hostname:
        return False
    host = hostname.lower()
    for pattern in allowed_hosts:
        candidate = pattern.lower()
        if candidate.startswith("."):
            if len(candidate) > 1 and len(host) > len(candidate) and host.endswith(candidate):
                return True
        elif host == candidate:
            return True
    return False


def _request_bytes(
    url: str,
    allowed_hosts: set[str],
    default_accept: str,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
    max_bytes: int = 2_000_000,
    retries: int = 2,
    backoff: float = 0.25,
    opener: Callable[..., object] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    allowed_ports: set[int | None] | None = None,
) -> bytes:
    parsed = urlsplit(url)
    effective_ports = {None, 443} if allowed_ports is None else (set(allowed_ports) | {None})
    if (
        parsed.scheme != "https"
        or not _host_allowed(parsed.hostname, allowed_hosts)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in effective_ports
    ):
        raise FetchError(f"Blocked URL outside HTTPS host allowlist: {url}")

    request_headers = {"Accept": default_accept, "User-Agent": "JobRadarVN/0.1"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    if opener is None:
        safe_opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirect(),
        )
        opener = safe_opener.open
    for attempt in range(retries + 1):
        try:
            with opener(request, timeout=timeout) as response:
                body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise FetchError(f"Response exceeds {max_bytes} byte limit")
            return body
        except urllib.error.HTTPError as exc:
            exc.close()
            retryable = exc.code == 429 or exc.code in {500, 502, 503, 504}
            if not retryable or attempt >= retries:
                raise FetchError(f"HTTP {exc.code} from {parsed.hostname}") from exc
            delay = min(backoff * (2**attempt), 2.0)
            retry_after = exc.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = min(float(retry_after), 2.0)
            sleep(delay)
        except urllib.error.URLError as exc:
            retryable = isinstance(
                exc.reason,
                (
                    TimeoutError,
                    socket.timeout,
                    ConnectionResetError,
                    ConnectionAbortedError,
                    ConnectionRefusedError,
                    socket.gaierror,
                ),
            )
            if not retryable:
                raise FetchError(
                    f"Non-retryable network error from {parsed.hostname}: {exc.reason}"
                ) from exc
            if attempt >= retries:
                raise FetchError(f"Network error from {parsed.hostname}: {exc.reason}") from exc
            sleep(min(backoff * (2**attempt), 2.0))
    raise FetchError("Request retry loop ended unexpectedly")


def request_json(
    url: str,
    allowed_hosts: set[str],
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
    max_bytes: int = 2_000_000,
    retries: int = 2,
    backoff: float = 0.25,
    opener: Callable[..., object] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    allowed_ports: set[int | None] | None = None,
) -> object:
    """Fetch JSON over HTTPS within the given host and port allowlists."""
    body = _request_bytes(
        url=url,
        allowed_hosts=allowed_hosts,
        default_accept="application/json",
        method=method,
        data=data,
        headers=headers,
        timeout=timeout,
        max_bytes=max_bytes,
        retries=retries,
        backoff=backoff,
        opener=opener,
        sleep=sleep,
        allowed_ports=allowed_ports,
    )
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FetchError(f"Invalid JSON response: {exc}") from exc


def request_text(
    url: str,
    allowed_hosts: set[str],
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
    max_bytes: int = 2_000_000,
    retries: int = 2,
    backoff: float = 0.25,
    opener: Callable[..., object] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    allowed_ports: set[int | None] | None = None,
) -> str:
    """Fetch UTF-8 text/HTML over HTTPS within the given host and port allowlists."""
    body = _request_bytes(
        url=url,
        allowed_hosts=allowed_hosts,
        default_accept="text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        method=method,
        data=data,
        headers=headers,
        timeout=timeout,
        max_bytes=max_bytes,
        retries=retries,
        backoff=backoff,
        opener=opener,
        sleep=sleep,
        allowed_ports=allowed_ports,
    )
    return body.decode("utf-8", errors="replace")
