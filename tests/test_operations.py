"""Every generated method against the API description: HTTP method, path, query and body."""

from __future__ import annotations

import inspect
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pytest

from noderings import AsyncNodeRings, NodeRings

from ._operations import OPERATIONS
from .conftest import Recorder

SPEC = json.loads((Path(__file__).parent.parent / "api" / "openapi.json").read_text())
SCHEMAS = SPEC["components"]["schemas"]
BY_ID: dict[str, tuple[str, str, dict[str, Any]]] = {}
for _path, _methods in SPEC["paths"].items():
    for _m, _op in _methods.items():
        BY_ID[_op["operationId"]] = (_path, _m.upper(), _op)

SKIP_KW = {"extra_body", "extra_query", "timeout"}


def sample(annotation: str) -> Any:
    a = annotation.replace(" | None", "")
    if a.startswith("list["):
        return [sample(a[5:-1])]
    if a.startswith("dict["):
        return {"k": "v"} if a == "dict[str, str]" else {}
    if a.endswith("| dict[str, Any]"):
        return {}
    if a.startswith("m.") and a.endswith("| str"):
        return "VALUE_X"
    return {
        "bool": True,
        "int": 7,
        "float": 1.5,
        "str": "v",
        "bytes": b"hi",
        "datetime": datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
    }.get(a, "v")


def body_schema(op: dict[str, Any]) -> dict[str, Any] | None:
    rb = op.get("requestBody")
    if not rb:
        return None
    if "$ref" in rb:
        rb = SPEC["components"]["requestBodies"][rb["$ref"].rsplit("/", 1)[1]]
    s = rb["content"]["application/json"]["schema"]
    if "$ref" in s:
        return SCHEMAS[s["$ref"].rsplit("/", 1)[1]]
    return s


def build_call(method: Any) -> tuple[list[str], dict[str, Any]]:
    sig = inspect.signature(method)
    pos, kw = [], {}
    for name, p in sig.parameters.items():
        if p.kind is p.POSITIONAL_OR_KEYWORD:
            pos.append(f"a/{name} b")  # a slash and a space must be escaped
        elif p.kind is p.KEYWORD_ONLY and name not in SKIP_KW:
            kw[name] = sample(str(p.annotation))
    return pos, kw


def check(rec: Recorder, service: str, operation_id: str, pos: list[str]) -> None:
    path, http, op = BY_ID[operation_id]
    req = rec.last
    assert req.method == http, operation_id
    raw_path = req.url.raw_path.decode().split("?")[0]
    expected = path
    for value, name in zip(pos, re.findall(r"\{([^}]+)\}", path), strict=False):
        expected = expected.replace("{" + name + "}", "a%2F" + value[2:].replace(" ", "%20").replace("/", "%2F"))
    assert raw_path == expected, (operation_id, raw_path, expected)
    # Every query parameter of the operation is sent under its API name, and nothing else.
    want_q = {p["name"] for p in op.get("parameters", []) if p["in"] == "query"}
    got_q = {k for k, _ in parse_qsl(urlsplit(str(req.url)).query, keep_blank_values=True)}
    assert got_q == want_q, operation_id
    # Every writable body field is sent under its API name.
    bs = body_schema(op)
    if bs is None:
        assert not req.content, operation_id
    else:
        body = json.loads(req.content)
        want_b = {k for k, v in (bs.get("properties") or {}).items() if not v.get("readOnly")}
        assert set(body) == want_b, operation_id
        assert req.headers["content-type"] == "application/json"
    assert req.headers["authorization"] == "Bearer tok"


def test_covers_every_operation() -> None:
    excluded = {"WebhookService", "EnforcementService"}
    want = {oid for oid, (_, _, op) in BY_ID.items() if (op.get("tags") or [""])[0] not in excluded}
    assert {oid for _, _, oid in OPERATIONS} == want
    assert len(OPERATIONS) == 485


@pytest.mark.parametrize(("service", "method", "operation_id"), OPERATIONS, ids=[o[2] for o in OPERATIONS])
def test_sync(client: NodeRings, rec: Recorder, service: str, method: str, operation_id: str) -> None:
    fn = getattr(getattr(client, service), method)
    pos, kw = build_call(fn)
    fn(*pos, **kw)
    check(rec, service, operation_id, pos)


@pytest.mark.parametrize(("service", "method", "operation_id"), OPERATIONS, ids=[o[2] for o in OPERATIONS])
async def test_async(aclient: AsyncNodeRings, rec: Recorder, service: str, method: str, operation_id: str) -> None:
    fn = getattr(getattr(aclient, service), method)
    pos, kw = build_call(fn)
    await fn(*pos, **kw)
    check(rec, service, operation_id, pos)


def test_every_model_builds() -> None:
    from noderings import models

    for name in models.__all__:
        c = getattr(models, name)
        if isinstance(c, type) and issubclass(c, models.Model):
            c.model_rebuild()
            c()  # every field has a default
