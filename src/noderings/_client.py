"""The NodeRings clients."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from . import models as m
from ._base import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT, AsyncAPIClient, SyncAPIClient
from ._errors import NotFoundError
from ._services import _AsyncServices, _Services

__all__ = ["DOMAIN_ORDER_FINAL_STATES", "AsyncNodeRings", "NodeRings", "WaitTimeoutError"]


class WaitTimeoutError(TimeoutError):
    """A wait helper gave up. ``last`` is the last state read, if any."""

    def __init__(self, message: str, last: Any = None) -> None:
        super().__init__(message)
        self.last = last


def _status(vm: m.VirtualMachine | None) -> str:
    return str(vm.operation_status) if vm is not None and vm.operation_status is not None else "unknown"


#: Domain order states that no longer change.
DOMAIN_ORDER_FINAL_STATES: frozenset[str] = frozenset(
    str(s)
    for s in (
        m.DomainOrderState.COMPLETED,
        m.DomainOrderState.PARTIALLY_COMPLETED,
        m.DomainOrderState.FAILED,
        m.DomainOrderState.CANCELED,
        m.DomainOrderState.EXPIRED,
    )
)


def _order_final(order: m.DomainOrder) -> bool:
    return order.state is not None and str(order.state) in DOMAIN_ORDER_FINAL_STATES


def _order_state(order: m.DomainOrder | None) -> str:
    return str(order.state) if order is not None and order.state is not None else "unknown"


class NodeRings(SyncAPIClient, _Services):
    """A client for the NodeRings API.

    Every API area is an attribute (``virtual_machine``, ``dns_zone``,
    ``dns_record``, ``firewall``, ``marketplace``, and so on). Each method
    calls one API operation; paged lists also have an ``..._all`` method
    that yields every result.

    Args:
        token: A NodeRings service account token. Defaults to the
            ``NODERINGS_TOKEN`` environment variable.
        organization_id: Send every request in this organization (the
            ``X-Organization-ID`` header). Defaults to ``NODERINGS_ORGANIZATION_ID``,
            else the token's own organization.
        base_url: Another API endpoint, for example a test environment.
            Defaults to ``NODERINGS_BASE_URL``, else https://api.noderings.com.
        timeout: Seconds per request (or an ``httpx.Timeout``). Default 60.
        max_retries: How often a failed request is retried. Default 3; 0 turns
            retrying off. Retried: rate limits (HTTP 429, unless a plan quota is
            used up), and connection errors and HTTP 502, 503 and 504 when the
            request is safe to repeat (reads, PUT, DELETE, and creates that
            carry an idempotency key). ``Retry-After`` is honoured.
        min_backoff, max_backoff: The first and largest wait between attempts,
            in seconds. Default 0.5 and 10.
        user_agent: A product token such as ``"my-app/1.2"``, sent in front of
            the SDK's own User-Agent.
        http_client: Your own ``httpx.Client``, for proxies or custom TLS.

    Use it as a context manager, or call :meth:`close` when done::

        with NodeRings() as client:
            for vm in client.virtual_machine.list_virtual_machines_all():
                print(vm.name, vm.operation_status)
    """

    def __init__(
        self,
        token: str | None = None,
        *,
        organization_id: str | None = None,
        base_url: str | None = None,
        timeout: float | httpx.Timeout | None = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        min_backoff: float = 0.5,
        max_backoff: float = 10.0,
        user_agent: str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        super().__init__(
            token,
            organization_id=organization_id,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            min_backoff=min_backoff,
            max_backoff=max_backoff,
            user_agent=user_agent,
            http_client=http_client,
        )
        self._init_services()

    def __enter__(self) -> NodeRings:
        return self

    def wait_for_virtual_machine(
        self,
        id: str,
        until: Callable[[m.VirtualMachine], bool],
        *,
        interval: float = 5.0,
        timeout: float = 900.0,
    ) -> m.VirtualMachine:
        """Poll a virtual machine until ``until(vm)`` is true and return it.

        Raises :class:`WaitTimeoutError` after ``timeout`` seconds (default 15
        minutes), and :class:`NotFoundError` if the machine does not exist.
        """
        deadline = time.monotonic() + timeout
        last: m.VirtualMachine | None = None
        while True:
            last = self.virtual_machine.get_virtual_machine(id)
            if until(last):
                return last
            if time.monotonic() + interval > deadline:
                raise WaitTimeoutError(
                    f"waiting for virtual machine {id}: timed out (last status {_status(last)})", last
                )
            time.sleep(interval)

    def wait_for_virtual_machine_status(
        self, id: str, *statuses: m.OperationStatus | str, interval: float = 5.0, timeout: float = 900.0
    ) -> m.VirtualMachine:
        """Wait until the virtual machine is in one of ``statuses``, for example ``OperationStatus.STARTED``."""
        want = {str(s) for s in statuses}
        return self.wait_for_virtual_machine(
            id, lambda vm: str(vm.operation_status) in want, interval=interval, timeout=timeout
        )

    def wait_for_virtual_machine_deleted(self, id: str, *, interval: float = 5.0, timeout: float = 900.0) -> None:
        """Wait until the virtual machine is gone."""
        try:
            self.wait_for_virtual_machine(
                id, lambda vm: vm.operation_status == m.OperationStatus.DELETED, interval=interval, timeout=timeout
            )
        except NotFoundError:
            return

    def wait_for_domain_order(
        self,
        id: str,
        until: Callable[[m.DomainOrder], bool] | None = None,
        *,
        interval: float = 5.0,
        timeout: float = 900.0,
    ) -> m.DomainOrder:
        """Poll a domain order until ``until(order)`` is true and return it.

        Without ``until``, waits until the order is final: completed, partially
        completed, failed, canceled or expired (:data:`DOMAIN_ORDER_FINAL_STATES`).
        Raises :class:`WaitTimeoutError` after ``timeout`` seconds (default 15
        minutes), and :class:`NotFoundError` if the order does not exist.
        """
        check = until or _order_final
        deadline = time.monotonic() + timeout
        while True:
            last = self.domain_order.get_domain_order(id)
            if check(last):
                return last
            if time.monotonic() + interval > deadline:
                raise WaitTimeoutError(
                    f"waiting for domain order {id}: timed out (last state {_order_state(last)})", last
                )
            time.sleep(interval)


class AsyncNodeRings(AsyncAPIClient, _AsyncServices):
    """The asyncio version of :class:`NodeRings`, with the same arguments and API areas::

    async with AsyncNodeRings() as client:
        async for vm in client.virtual_machine.list_virtual_machines_all():
            print(vm.name)
    """

    def __init__(
        self,
        token: str | None = None,
        *,
        organization_id: str | None = None,
        base_url: str | None = None,
        timeout: float | httpx.Timeout | None = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        min_backoff: float = 0.5,
        max_backoff: float = 10.0,
        user_agent: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            token,
            organization_id=organization_id,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            min_backoff=min_backoff,
            max_backoff=max_backoff,
            user_agent=user_agent,
            http_client=http_client,
        )
        self._init_services()

    async def __aenter__(self) -> AsyncNodeRings:
        return self

    async def wait_for_virtual_machine(
        self,
        id: str,
        until: Callable[[m.VirtualMachine], bool | Awaitable[bool]],
        *,
        interval: float = 5.0,
        timeout: float = 900.0,
    ) -> m.VirtualMachine:
        """Poll a virtual machine until ``until(vm)`` is true and return it. See :meth:`NodeRings.wait_for_virtual_machine`."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            last = await self.virtual_machine.get_virtual_machine(id)
            done = until(last)
            if not isinstance(done, bool):
                done = await done
            if done:
                return last
            if loop.time() + interval > deadline:
                raise WaitTimeoutError(
                    f"waiting for virtual machine {id}: timed out (last status {_status(last)})", last
                )
            await asyncio.sleep(interval)

    async def wait_for_virtual_machine_status(
        self, id: str, *statuses: m.OperationStatus | str, interval: float = 5.0, timeout: float = 900.0
    ) -> m.VirtualMachine:
        """Wait until the virtual machine is in one of ``statuses``."""
        want = {str(s) for s in statuses}
        return await self.wait_for_virtual_machine(
            id, lambda vm: str(vm.operation_status) in want, interval=interval, timeout=timeout
        )

    async def wait_for_virtual_machine_deleted(self, id: str, *, interval: float = 5.0, timeout: float = 900.0) -> None:
        """Wait until the virtual machine is gone."""
        try:
            await self.wait_for_virtual_machine(
                id, lambda vm: vm.operation_status == m.OperationStatus.DELETED, interval=interval, timeout=timeout
            )
        except NotFoundError:
            return

    async def wait_for_domain_order(
        self,
        id: str,
        until: Callable[[m.DomainOrder], bool | Awaitable[bool]] | None = None,
        *,
        interval: float = 5.0,
        timeout: float = 900.0,
    ) -> m.DomainOrder:
        """Poll a domain order until it is final (or ``until(order)`` is true). See :meth:`NodeRings.wait_for_domain_order`."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            last = await self.domain_order.get_domain_order(id)
            if until is None:
                done: bool | Awaitable[bool] = _order_final(last)
            else:
                done = until(last)
            if not isinstance(done, bool):
                done = await done
            if done:
                return last
            if loop.time() + interval > deadline:
                raise WaitTimeoutError(
                    f"waiting for domain order {id}: timed out (last state {_order_state(last)})", last
                )
            await asyncio.sleep(interval)
