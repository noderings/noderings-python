"""The Python SDK for the NodeRings API.

    from noderings import NodeRings

    client = NodeRings()  # reads NODERINGS_TOKEN
    for vm in client.virtual_machine.list_virtual_machines_all():
        print(vm.name, vm.ipv4)

Every model is available as ``noderings.models.<Name>`` and, for convenience,
as ``noderings.<Name>``.
"""

from __future__ import annotations

from typing import Any

from . import models
from ._base import DEFAULT_BASE_URL, NOT_GIVEN, NotGiven
from ._client import DOMAIN_ORDER_FINAL_STATES, AsyncNodeRings, NodeRings, WaitTimeoutError
from ._errors import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    Code,
    ConflictError,
    InternalServerError,
    NodeRingsError,
    NotFoundError,
    PermissionDeniedError,
    QuotaExceededError,
    RateLimitError,
)
from ._version import __version__

__all__ = [
    "DEFAULT_BASE_URL",
    "NOT_GIVEN",
    "DOMAIN_ORDER_FINAL_STATES",
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "AsyncNodeRings",
    "AuthenticationError",
    "BadRequestError",
    "Code",
    "ConflictError",
    "InternalServerError",
    "NodeRings",
    "NodeRingsError",
    "NotFoundError",
    "NotGiven",
    "PermissionDeniedError",
    "QuotaExceededError",
    "RateLimitError",
    "WaitTimeoutError",
    "__version__",
    "models",
]


def __getattr__(name: str) -> Any:
    # noderings.VirtualMachine is noderings.models.VirtualMachine.
    if name in models.__all__:
        return getattr(models, name)
    raise AttributeError(f"module 'noderings' has no attribute {name!r}")
