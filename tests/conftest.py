from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from noderings import AsyncNodeRings, NodeRings


class Recorder:
    """An httpx transport that records requests and answers from a queue or a function."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[httpx.Response | Exception] = []
        self.default: Callable[[httpx.Request], httpx.Response] = lambda r: httpx.Response(200, json={})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.responses:
            r = self.responses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        return self.default(request)

    @property
    def last(self) -> httpx.Request:
        return self.requests[-1]

    def body(self, i: int = -1) -> Any:
        c = self.requests[i].content
        return json.loads(c) if c else None


@pytest.fixture
def rec() -> Recorder:
    return Recorder()


@pytest.fixture
def client(rec: Recorder) -> NodeRings:
    return NodeRings(
        "tok",
        base_url="https://api.test",
        http_client=httpx.Client(transport=httpx.MockTransport(rec)),
        min_backoff=0,
        max_backoff=0,
    )


@pytest.fixture
def aclient(rec: Recorder) -> AsyncNodeRings:
    return AsyncNodeRings(
        "tok",
        base_url="https://api.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(rec)),
        min_backoff=0,
        max_backoff=0,
    )
