"""Errors raised by the SDK."""

from __future__ import annotations

import json
from enum import IntEnum
from typing import Any

import httpx

__all__ = [
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "AuthenticationError",
    "BadRequestError",
    "Code",
    "ConflictError",
    "InternalServerError",
    "NodeRingsError",
    "NotFoundError",
    "PermissionDeniedError",
    "QuotaExceededError",
    "RateLimitError",
]


class Code(IntEnum):
    """A gRPC status code, as the API puts it in error bodies."""

    OK = 0
    CANCELED = 1
    UNKNOWN = 2
    INVALID_ARGUMENT = 3
    DEADLINE_EXCEEDED = 4
    NOT_FOUND = 5
    ALREADY_EXISTS = 6
    PERMISSION_DENIED = 7
    RESOURCE_EXHAUSTED = 8
    FAILED_PRECONDITION = 9
    ABORTED = 10
    OUT_OF_RANGE = 11
    UNIMPLEMENTED = 12
    INTERNAL = 13
    UNAVAILABLE = 14
    DATA_LOSS = 15
    UNAUTHENTICATED = 16


_CODE_FROM_HTTP = {
    400: Code.INVALID_ARGUMENT,
    401: Code.UNAUTHENTICATED,
    403: Code.PERMISSION_DENIED,
    404: Code.NOT_FOUND,
    409: Code.ALREADY_EXISTS,
    429: Code.RESOURCE_EXHAUSTED,
    501: Code.UNIMPLEMENTED,
    503: Code.UNAVAILABLE,
    504: Code.DEADLINE_EXCEEDED,
}


class NodeRingsError(Exception):
    """Base class of every error the SDK raises."""


class APIConnectionError(NodeRingsError):
    """The API could not be reached: DNS, connection or TLS failure."""


class APITimeoutError(APIConnectionError):
    """The request timed out."""


class APIError(NodeRingsError):
    """The API answered with an error.

    Attributes:
        status_code: The HTTP status code.
        code: The API's gRPC status code (:class:`Code`).
        message: The API's message, meant for people.
        details: The structured details, for example a ``google.rpc.ErrorInfo``
            with a reason such as ``VM_LIMIT_REACHED``.
        method, path: The request.
    """

    def __init__(
        self,
        status_code: int,
        code: Code,
        message: str,
        details: list[dict[str, Any]],
        method: str,
        path: str,
        headers: httpx.Headers | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.method = method
        self.path = path
        self.headers = headers or httpx.Headers()
        super().__init__(str(self))

    def __str__(self) -> str:
        msg = self.message.strip() or httpx.codes.get_reason_phrase(self.status_code)
        return f"{self.method} {self.path}: {msg} (HTTP {self.status_code})"

    @property
    def reason(self) -> str:
        """The reason of the first ``google.rpc.ErrorInfo`` detail, or ``""``."""
        for d in self.details:
            if str(d.get("@type", "")).endswith("google.rpc.ErrorInfo") and d.get("reason"):
                return str(d["reason"])
        return ""

    @property
    def is_quota_exceeded(self) -> bool:
        """A plan quota, such as the number of virtual machines, is used up."""
        return self.reason.endswith("LIMIT_REACHED")

    @property
    def is_busy(self) -> bool:
        """Another operation on the resource is still running. The call succeeds when retried later."""
        return self.code == Code.FAILED_PRECONDITION and "in progress" in self.message.lower()


class BadRequestError(APIError):
    """HTTP 400: the request was rejected as invalid."""


class AuthenticationError(APIError):
    """HTTP 401: the token is missing or was rejected."""


class PermissionDeniedError(APIError):
    """HTTP 403: the token lacks a permission."""


class NotFoundError(APIError):
    """HTTP 404: the resource does not exist."""


class ConflictError(APIError):
    """HTTP 409: the resource already exists, or the change conflicts with its state."""


class RateLimitError(APIError):
    """HTTP 429: the API asked to slow down. The SDK has already retried."""


class QuotaExceededError(APIError):
    """HTTP 429 with a reason ending in ``LIMIT_REACHED``: a plan quota is used up. Not retried."""


class InternalServerError(APIError):
    """HTTP 500 or above."""


def error_from_response(resp: httpx.Response, method: str, path: str) -> APIError:
    code: Code | None = None
    message = ""
    details: list[dict[str, Any]] = []
    try:
        raw = json.loads(resp.content)
    except ValueError:
        raw = None
    if isinstance(raw, dict):
        try:
            code = Code(int(raw.get("code") or 0)) or None
        except ValueError:
            code = Code.UNKNOWN
        message = str(raw.get("message") or "")
        details = [d for d in raw.get("details") or [] if isinstance(d, dict)]
    else:
        message = resp.text.strip()
        if len(message) > 300:
            message = message[:300] + "..."
    if not code:
        code = _CODE_FROM_HTTP.get(resp.status_code, Code.UNKNOWN)
    status = resp.status_code
    cls: type[APIError]
    if status == 400:
        cls = BadRequestError
    elif status == 401:
        cls = AuthenticationError
    elif status == 403:
        cls = PermissionDeniedError
    elif status == 404:
        cls = NotFoundError
    elif status == 409:
        cls = ConflictError
    elif status == 429:
        cls = RateLimitError
    elif status >= 500:
        cls = InternalServerError
    else:
        cls = APIError
    err = cls(status, code, message, details, method, path, resp.headers)
    if status == 429 and err.is_quota_exceeded:
        err = QuotaExceededError(status, code, message, details, method, path, resp.headers)
    return err
