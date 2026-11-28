"""The HTTP core shared by NodeRings and AsyncNodeRings."""

from __future__ import annotations

import asyncio
import email.utils
import logging
import os
import random
import time
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, TypeVar, Union
from urllib.parse import quote

import httpx

from ._errors import APIConnectionError, APIError, APITimeoutError, error_from_response
from ._types import Model
from ._version import __version__

if TYPE_CHECKING:
    from typing import TypeAlias

__all__ = ["DEFAULT_BASE_URL", "NOT_GIVEN", "NotGiven", "Timeout"]

DEFAULT_BASE_URL = "https://api.noderings.com"
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_RETRIES = 3

logger = logging.getLogger("noderings")

M = TypeVar("M", bound=Model)


class NotGiven:
    """The default of ``timeout``: use the client's own setting."""

    _instance: NotGiven | None = None

    def __new__(cls) -> NotGiven:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "NOT_GIVEN"


NOT_GIVEN = NotGiven()

Timeout: TypeAlias = Union[float, httpx.Timeout, None, NotGiven]


# ---------------------------------------------------------------- request building


def _path(v: Any) -> str:
    """One path segment, percent-escaped."""
    if isinstance(v, Enum):
        v = v.value
    return quote(str(v), safe="")


def _scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Enum):
        return str(v.value)
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return str(v.astimezone(timezone.utc).isoformat()).replace("+00:00", "Z")
    return str(v)


def _query(extra: dict[str, Any] | None, *pairs: tuple[str, Any]) -> list[tuple[str, Any]]:
    """Query parameters, leaving out the ones that are None."""
    out: list[tuple[str, Any]] = []
    items = list(pairs) + list((extra or {}).items())
    for name, v in items:
        if v is None:
            continue
        if isinstance(v, (list, tuple, set)):
            out.extend((name, _scalar(x)) for x in v)
        else:
            out.append((name, _scalar(v)))
    return out


def _body(model: type[M], extra: dict[str, Any] | None, idempotent: bool, *pairs: tuple[str, Any]) -> dict[str, Any]:
    """A request body from keyword arguments, validated by its model.

    Only arguments that are not None are sent. Nested objects may be models or
    dicts (with snake_case or camelCase keys).
    """
    given = {name: v for name, v in pairs if v is not None}
    if idempotent and not given.get("idempotency_key"):
        given["idempotency_key"] = str(uuid.uuid4())
    obj = model.model_validate(given)
    body = obj.model_dump(mode="json", by_alias=True, exclude_unset=True)
    if extra:
        body.update(extra)
    return body


# ---------------------------------------------------------------- client core


class _BaseClient:
    def __init__(
        self,
        token: str | None,
        *,
        organization_id: str | None,
        base_url: str | None,
        timeout: float | httpx.Timeout | None,
        max_retries: int,
        min_backoff: float,
        max_backoff: float,
        user_agent: str | None,
    ) -> None:
        token = (token if token is not None else os.environ.get("NODERINGS_TOKEN", "")).strip()
        if not token:
            raise ValueError("a token is required: pass token=... or set NODERINGS_TOKEN")
        if max_retries < 0 or min_backoff < 0 or max_backoff < min_backoff:
            raise ValueError("invalid retry settings")
        base = (base_url or os.environ.get("NODERINGS_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
        parsed = httpx.URL(base)
        if parsed.scheme not in ("http", "https") or not parsed.host:
            raise ValueError(f"invalid base URL {base!r}")
        self._token = token
        self.organization_id = (organization_id or os.environ.get("NODERINGS_ORGANIZATION_ID") or "").strip() or None
        self.base_url = base
        self.timeout = timeout
        self.max_retries = max_retries
        self.min_backoff = min_backoff
        self.max_backoff = max_backoff
        ua = f"noderings-python/{__version__}"
        if user_agent and user_agent.strip():
            ua = user_agent.strip() + " " + ua
        self.user_agent = ua

    def __repr__(self) -> str:
        return f"{type(self).__name__}(base_url={self.base_url!r}, organization_id={self.organization_id!r})"

    def _headers(self, has_body: bool) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }
        if has_body:
            h["Content-Type"] = "application/json"
        if self.organization_id:
            h["X-Organization-ID"] = self.organization_id
        return h

    @staticmethod
    def _safe(method: str, idempotent: bool) -> bool:
        return method in ("GET", "HEAD", "PUT", "DELETE") or idempotent

    @staticmethod
    def _retryable(err: APIError, safe: bool) -> bool:
        if err.status_code == 429:
            return not err.is_quota_exceeded
        if err.status_code in (502, 503, 504):
            return safe
        return False

    def _backoff(self, attempt: int, hint: float) -> float:
        d = min(self.min_backoff * (2 ** min(attempt, 16)), self.max_backoff)
        d = d / 2 + random.uniform(0, d / 2)  # jitter
        if hint > d:
            d = min(hint, self.max_backoff)
        return float(d)

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float:
        v = resp.headers.get("Retry-After", "").strip()
        if not v:
            return 0.0
        if v.isdigit():
            return float(v)
        try:
            t = email.utils.parsedate_to_datetime(v)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, t.timestamp() - time.time())

    def _timeout(self, timeout: Timeout) -> float | httpx.Timeout | None:
        return self.timeout if isinstance(timeout, NotGiven) else timeout

    @staticmethod
    def _decode(resp: httpx.Response, cls: type[M], method: str, path: str) -> M:
        if not resp.content.strip():
            return cls()
        try:
            data = resp.json()
        except ValueError as e:
            raise APIError(
                resp.status_code,
                error_from_response(resp, method, path).code,
                f"invalid JSON in response: {e}",
                [],
                method,
                path,
                resp.headers,
            ) from e
        return cls.model_validate(data)


class SyncAPIClient(_BaseClient):
    def __init__(self, token: str | None, *, http_client: httpx.Client | None, **kw: Any) -> None:
        super().__init__(token, **kw)
        self._owns_http = http_client is None
        self._http = http_client or httpx.Client(timeout=self.timeout)

    def close(self) -> None:
        """Close the HTTP connections (only those the client opened itself)."""
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        body: Any = None,
        timeout: Timeout = NOT_GIVEN,
    ) -> Any:
        """Call any API path, for operations the SDK does not cover yet.

        ``body`` is sent as JSON when not None. Returns the decoded JSON (or
        None for an empty response).
        """
        resp = self._send(method.upper(), path, _query(query), body, False, timeout)
        return resp.json() if resp.content.strip() else None

    def _call(
        self,
        method: str,
        path: str,
        cls: type[M],
        *,
        query: list[tuple[str, Any]],
        body: Any,
        idempotent: bool,
        timeout: Timeout,
    ) -> M:
        resp = self._send(method, path, query, body, idempotent, timeout)
        return self._decode(resp, cls, method, path)

    def _send(
        self,
        method: str,
        path: str,
        query: list[tuple[str, Any]],
        body: Any,
        idempotent: bool,
        timeout: Timeout,
    ) -> httpx.Response:
        safe = self._safe(method, idempotent)
        url = self.base_url + path
        attempt = 0
        while True:
            start = time.monotonic()
            try:
                resp = self._http.request(
                    method,
                    url,
                    params=query or None,
                    json=body,
                    headers=self._headers(body is not None),
                    timeout=self._timeout(timeout),
                )
            except httpx.TimeoutException as e:
                logger.debug("noderings request failed: %s %s: %s", method, path, e)
                if not safe or attempt >= self.max_retries:
                    raise APITimeoutError(f"{method} {path}: {e}") from e
                time.sleep(self._backoff(attempt, 0))
                attempt += 1
                continue
            except httpx.TransportError as e:
                logger.debug("noderings request failed: %s %s: %s", method, path, e)
                if not safe or attempt >= self.max_retries:
                    raise APIConnectionError(f"{method} {path}: {e}") from e
                time.sleep(self._backoff(attempt, 0))
                attempt += 1
                continue
            logger.debug(
                "noderings request: %s %s -> %d in %.3fs", method, path, resp.status_code, time.monotonic() - start
            )
            if resp.is_success:
                return resp
            err = error_from_response(resp, method, path)
            if attempt >= self.max_retries or not self._retryable(err, safe):
                raise err
            time.sleep(self._backoff(attempt, self._retry_after(resp)))
            attempt += 1


class AsyncAPIClient(_BaseClient):
    def __init__(self, token: str | None, *, http_client: httpx.AsyncClient | None, **kw: Any) -> None:
        super().__init__(token, **kw)
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=self.timeout)

    async def close(self) -> None:
        """Close the HTTP connections (only those the client opened itself)."""
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> Any:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        body: Any = None,
        timeout: Timeout = NOT_GIVEN,
    ) -> Any:
        """Call any API path, for operations the SDK does not cover yet.

        ``body`` is sent as JSON when not None. Returns the decoded JSON (or
        None for an empty response).
        """
        resp = await self._send(method.upper(), path, _query(query), body, False, timeout)
        return resp.json() if resp.content.strip() else None

    async def _call(
        self,
        method: str,
        path: str,
        cls: type[M],
        *,
        query: list[tuple[str, Any]],
        body: Any,
        idempotent: bool,
        timeout: Timeout,
    ) -> M:
        resp = await self._send(method, path, query, body, idempotent, timeout)
        return self._decode(resp, cls, method, path)

    async def _send(
        self,
        method: str,
        path: str,
        query: list[tuple[str, Any]],
        body: Any,
        idempotent: bool,
        timeout: Timeout,
    ) -> httpx.Response:
        safe = self._safe(method, idempotent)
        url = self.base_url + path
        attempt = 0
        while True:
            start = time.monotonic()
            try:
                resp = await self._http.request(
                    method,
                    url,
                    params=query or None,
                    json=body,
                    headers=self._headers(body is not None),
                    timeout=self._timeout(timeout),
                )
            except httpx.TimeoutException as e:
                logger.debug("noderings request failed: %s %s: %s", method, path, e)
                if not safe or attempt >= self.max_retries:
                    raise APITimeoutError(f"{method} {path}: {e}") from e
                await asyncio.sleep(self._backoff(attempt, 0))
                attempt += 1
                continue
            except httpx.TransportError as e:
                logger.debug("noderings request failed: %s %s: %s", method, path, e)
                if not safe or attempt >= self.max_retries:
                    raise APIConnectionError(f"{method} {path}: {e}") from e
                await asyncio.sleep(self._backoff(attempt, 0))
                attempt += 1
                continue
            logger.debug(
                "noderings request: %s %s -> %d in %.3fs", method, path, resp.status_code, time.monotonic() - start
            )
            if resp.is_success:
                return resp
            err = error_from_response(resp, method, path)
            if attempt >= self.max_retries or not self._retryable(err, safe):
                raise err
            await asyncio.sleep(self._backoff(attempt, self._retry_after(resp)))
            attempt += 1


class _Service:
    def __init__(self, client: SyncAPIClient) -> None:
        self._client = client


class _ServiceAsync:
    def __init__(self, client: AsyncAPIClient) -> None:
        self._client = client
