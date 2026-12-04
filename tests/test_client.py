"""Core behaviour: auth, retries, errors, encoding, paging and waits."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest

import noderings
from noderings import (
    APIConnectionError,
    AsyncNodeRings,
    AuthenticationError,
    BadRequestError,
    Code,
    NodeRings,
    NotFoundError,
    QuotaExceededError,
    RateLimitError,
    WaitTimeoutError,
)
from noderings import models as m

from .conftest import Recorder


def err(status: int, code: int = 0, message: str = "boom", reason: str = "", headers: dict[str, str] | None = None):
    details = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}] if reason else []
    return httpx.Response(status, json={"code": code, "message": message, "details": details}, headers=headers)


def test_token_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NODERINGS_TOKEN", raising=False)
    with pytest.raises(ValueError, match="token"):
        NodeRings()
    monkeypatch.setenv("NODERINGS_TOKEN", " from-env ")
    assert NodeRings()._token == "from-env"


def test_invalid_settings() -> None:
    with pytest.raises(ValueError):
        NodeRings("t", base_url="not a url")
    with pytest.raises(ValueError):
        NodeRings("t", max_retries=-1)


def test_headers(rec: Recorder) -> None:
    c = NodeRings(
        "tok",
        organization_id="org-1",
        user_agent="my-app/1.2",
        base_url="https://api.test/",
        http_client=httpx.Client(transport=httpx.MockTransport(rec)),
    )
    c.virtual_machine.list_virtual_machines()
    h = rec.last.headers
    assert h["authorization"] == "Bearer tok"
    assert h["x-organization-id"] == "org-1"
    assert h["user-agent"] == f"my-app/1.2 noderings-python/{noderings.__version__}"
    assert h["accept"] == "application/json"
    assert str(rec.last.url) == "https://api.test/v1/virtual-machines"
    assert "tok" not in repr(c)


def test_decodes_response(client: NodeRings, rec: Recorder) -> None:
    rec.default = lambda r: httpx.Response(
        200,
        json={
            "id": "vm-1",
            "hostname": "web",
            "operationStatus": "OPERATION_STATUS_STARTED",
            "createTime": "2026-11-27T23:11:00Z",
            "brandNewField": {"x": 1},
        },
    )
    vm = client.virtual_machine.get_virtual_machine("vm-1")
    assert isinstance(vm, m.VirtualMachine)
    assert vm.hostname == "web"
    assert vm.operation_status is m.OperationStatus.STARTED
    assert vm.operation_status == "OPERATION_STATUS_STARTED"
    assert vm.model_extra == {"brandNewField": {"x": 1}}
    assert vm.tags == [] and vm.compliance_held is False  # proto defaults for missing fields


def test_null_means_unset(client: NodeRings, rec: Recorder) -> None:
    rec.default = lambda r: httpx.Response(200, json={"hostname": None, "tags": None, "bandwidthEgress": None})
    vm = client.virtual_machine.get_virtual_machine("x")
    assert vm.hostname == "" and vm.tags == [] and vm.bandwidth_egress is None
    assert vm.model_fields_set == set()


def test_unknown_enum_value_is_kept(client: NodeRings, rec: Recorder) -> None:
    rec.default = lambda r: httpx.Response(200, json={"operationStatus": "OPERATION_STATUS_NEW_THING"})
    vm = client.virtual_machine.get_virtual_machine("x")
    assert vm.operation_status == "OPERATION_STATUS_NEW_THING"
    assert str(vm.operation_status) == "OPERATION_STATUS_NEW_THING"


def test_create_body_and_idempotency_key(client: NodeRings, rec: Recorder) -> None:
    client.virtual_machine.create_virtual_machine(
        hostname="web-1",
        plan_id="p",
        region_id="r",
        distro=m.Distro.UBUNTU_26_04,
        ssh_key_ids=["k"],
        coupon={"code": "SAVE"},
        tags=["a"],
    )
    body = rec.body()
    key = body.pop("idempotencyKey")
    assert len(key) == 36
    assert body == {
        "hostname": "web-1",
        "planId": "p",
        "regionId": "r",
        "distro": "DISTRO_UBUNTU_26_04",
        "sshKeyIds": ["k"],
        "coupon": {"code": "SAVE"},
        "tags": ["a"],
    }
    client.virtual_machine.create_virtual_machine(hostname="x", idempotency_key="mine")
    assert rec.body()["idempotencyKey"] == "mine"


def test_false_and_zero_are_sent_none_is_not(client: NodeRings, rec: Recorder) -> None:
    client.dns_record.upsert_dns_record(
        "z",
        record=m.DNSRecord(name="www", type="A", rdata=["1.2.3.4"], ttl=0, system=False),
        extra_body={"custom": True},
    )
    body = rec.body()
    assert body == {
        "record": {"name": "www", "type": "A", "rdata": ["1.2.3.4"], "ttl": 0, "system": False},
        "custom": True,
    }
    client.dns_record.upsert_dns_record("z", record={"name": "www"})
    assert rec.body() == {"record": {"name": "www"}}


def test_nested_models_and_dicts(client: NodeRings, rec: Recorder) -> None:
    client.dns_zone.create_dns_zone(
        name="example.com",
        records=[m.DNSRecord(name="a", type="A", rdata=["1.1.1.1"]), {"name": "b", "type": "CNAME", "rdata": ["a"]}],
    )
    recs = rec.body()["records"]
    assert recs == [{"name": "a", "type": "A", "rdata": ["1.1.1.1"]}, {"name": "b", "type": "CNAME", "rdata": ["a"]}]


def test_query_encoding(client: NodeRings, rec: Recorder) -> None:
    client.virtual_machine.list_virtual_machines(
        page=0,
        page_size=5,
        filter_operation_status=m.OperationStatus.STARTED,
        extra_query={"x": ["1", "2"], "flag": False},
    )
    q = rec.last.url.params
    assert q["page"] == "0" and q["pageSize"] == "5"
    assert q["filterOperationStatus"] == "OPERATION_STATUS_STARTED"
    assert q.get_list("x") == ["1", "2"] and q["flag"] == "false"
    assert noderings._base._query(None, ("t", datetime(2026, 1, 2, tzinfo=timezone.utc))) == [
        ("t", "2026-01-02T00:00:00Z")
    ]


def test_path_escaping(client: NodeRings, rec: Recorder) -> None:
    client.virtual_machine.get_virtual_machine("a/b c?")
    assert rec.last.url.raw_path == b"/v1/virtual-machines/a%2Fb%20c%3F"


def test_int64_and_bytes() -> None:
    class T(m.Model):
        n: noderings._types.Int64 = 0
        b: noderings._types.Base64Bytes | None = None

    t = T.model_validate({"n": "9007199254740993", "b": "aGk="})
    assert t.n == 9007199254740993 and t.b == b"hi"
    assert json.loads(t.model_dump_json()) == {"n": "9007199254740993", "b": "aGk="}
    assert T.model_validate({"b": "aGk"}).b == b"hi"  # unpadded / URL-safe too


def test_retries_rate_limit_then_succeeds(client: NodeRings, rec: Recorder) -> None:
    rec.responses = [
        err(429, 8, headers={"Retry-After": "0"}),
        err(503, 14),
        httpx.Response(200, json={"hostname": "ok"}),
    ]
    assert client.virtual_machine.get_virtual_machine("x").hostname == "ok"
    assert len(rec.requests) == 3


def test_retry_after_is_honoured(client: NodeRings) -> None:
    assert client._retry_after(httpx.Response(429, headers={"Retry-After": "3"})) == 3
    assert client._retry_after(httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"})) == 0
    assert client._retry_after(httpx.Response(429)) == 0
    client.max_backoff = 10
    assert client._backoff(0, 5) == 5


def test_quota_is_not_retried(client: NodeRings, rec: Recorder) -> None:
    rec.responses = [err(429, 8, "VM limit reached", reason="VM_LIMIT_REACHED")]
    with pytest.raises(QuotaExceededError) as e:
        client.virtual_machine.create_virtual_machine(hostname="x")
    assert e.value.reason == "VM_LIMIT_REACHED" and e.value.is_quota_exceeded
    assert len(rec.requests) == 1


def test_unsafe_post_is_not_retried_on_503(client: NodeRings, rec: Recorder) -> None:
    rec.responses = [err(503, 14)]
    with pytest.raises(noderings.InternalServerError):
        client.dns_zone.create_dns_zone(name="example.com")
    assert len(rec.requests) == 1


def test_create_with_key_is_retried_on_503(client: NodeRings, rec: Recorder) -> None:
    rec.responses = [err(503, 14), httpx.Response(200, json={})]
    client.virtual_machine.create_virtual_machine(hostname="x")
    assert len(rec.requests) == 2
    assert rec.body(0)["idempotencyKey"] == rec.body(1)["idempotencyKey"]


def test_gives_up_after_max_retries(rec: Recorder) -> None:
    c = NodeRings(
        "t", max_retries=2, min_backoff=0, max_backoff=0, http_client=httpx.Client(transport=httpx.MockTransport(rec))
    )
    rec.default = lambda r: err(502)
    with pytest.raises(noderings.InternalServerError):
        c.virtual_machine.list_virtual_machines()
    assert len(rec.requests) == 3


def test_connection_errors(client: NodeRings, rec: Recorder) -> None:
    rec.responses = [httpx.ConnectError("down"), httpx.Response(200, json={})]
    client.virtual_machine.list_virtual_machines()
    assert len(rec.requests) == 2
    rec.responses = [httpx.ConnectError("down")]
    with pytest.raises(APIConnectionError):
        client.dns_zone.create_dns_zone(name="x")
    rec.responses = [httpx.ReadTimeout("slow")] * 4
    with pytest.raises(noderings.APITimeoutError):
        client.virtual_machine.list_virtual_machines()


@pytest.mark.parametrize(
    ("status", "cls", "code"),
    [
        (400, BadRequestError, Code.INVALID_ARGUMENT),
        (401, AuthenticationError, Code.UNAUTHENTICATED),
        (403, noderings.PermissionDeniedError, Code.PERMISSION_DENIED),
        (404, NotFoundError, Code.NOT_FOUND),
        (409, noderings.ConflictError, Code.ALREADY_EXISTS),
        (500, noderings.InternalServerError, Code.UNKNOWN),
    ],
)
def test_error_classes(client: NodeRings, rec: Recorder, status: int, cls: type, code: Code) -> None:
    rec.responses = [httpx.Response(status, text="plain text")]
    with pytest.raises(cls) as e:
        client.dns_zone.create_dns_zone(name="x")
    assert e.value.code == code and e.value.status_code == status
    assert "POST /v1/dns/zones" in str(e.value) and "plain text" in str(e.value)


def test_error_body_and_busy(client: NodeRings, rec: Recorder) -> None:
    rec.responses = [err(400, 9, "operation in progress")]
    with pytest.raises(BadRequestError) as e:
        client.virtual_machine.delete_virtual_machine("x")
    assert e.value.code == Code.FAILED_PRECONDITION and e.value.is_busy
    rec.responses = [err(429, 8)]
    client.max_retries = 0
    with pytest.raises(RateLimitError):
        client.virtual_machine.list_virtual_machines()


def test_raw_request(client: NodeRings, rec: Recorder) -> None:
    rec.default = lambda r: httpx.Response(200, json={"ok": 1})
    assert client.request("get", "/v1/anything", query={"a": 1}) == {"ok": 1}
    assert str(rec.last.url) == "https://api.test/v1/anything?a=1"
    rec.default = lambda r: httpx.Response(204)
    assert client.request("DELETE", "/v1/x", body={"a": 1}) is None
    assert rec.body() == {"a": 1}


def test_timeout_per_call(client: NodeRings, rec: Recorder) -> None:
    client.virtual_machine.list_virtual_machines(timeout=2.5)
    assert rec.last.extensions["timeout"]["read"] == 2.5


def paged(total: int, field: str = "virtualMachines"):
    def handler(r: httpx.Request) -> httpx.Response:
        page, size = int(r.url.params["page"]), int(r.url.params["pageSize"])
        items = [{"id": str(i)} for i in range(page * size, min(total, (page + 1) * size))]
        return httpx.Response(200, json={field: items, "totalCount": total})

    return handler


def test_list_all(client: NodeRings, rec: Recorder) -> None:
    rec.default = paged(250)
    ids = [vm.id for vm in client.virtual_machine.list_virtual_machines_all()]
    assert ids == [str(i) for i in range(250)]
    assert [r.url.params["page"] for r in rec.requests] == ["0", "1", "2"]
    rec.requests.clear()
    rec.default = paged(10)
    assert len(list(client.virtual_machine.list_virtual_machines_all(page_size=5))) == 10
    assert len(rec.requests) == 2  # stops at totalCount, no empty third page


def test_wait_helpers(client: NodeRings, rec: Recorder) -> None:
    statuses = iter(["OPERATION_STATUS_CREATED", "OPERATION_STATUS_CREATED", "OPERATION_STATUS_STARTED"])
    rec.default = lambda r: httpx.Response(200, json={"id": "x", "operationStatus": next(statuses)})
    vm = client.wait_for_virtual_machine_status("x", m.OperationStatus.STARTED, interval=0)
    assert vm.operation_status == m.OperationStatus.STARTED and len(rec.requests) == 3

    rec.default = lambda r: httpx.Response(200, json={"id": "x", "operationStatus": "OPERATION_STATUS_CREATED"})
    with pytest.raises(WaitTimeoutError) as e:
        client.wait_for_virtual_machine_status("x", "OPERATION_STATUS_STARTED", interval=0.01, timeout=0.05)
    assert e.value.last.operation_status == m.OperationStatus.CREATED

    rec.default = lambda r: err(404, 5)
    client.wait_for_virtual_machine_deleted("x", interval=0)


def test_wait_for_domain_order(client: NodeRings, rec: Recorder) -> None:
    states = iter(["DOMAIN_ORDER_STATE_AUTHORIZED", "DOMAIN_ORDER_STATE_PROCESSING", "DOMAIN_ORDER_STATE_COMPLETED"])
    rec.default = lambda r: httpx.Response(200, json={"id": "o", "state": next(states)})
    order = client.wait_for_domain_order("o", interval=0)
    assert order.state == m.DomainOrderState.COMPLETED and len(rec.requests) == 3
    assert rec.requests[0].url.path == "/v1/registrar/orders/o"

    rec.default = lambda r: httpx.Response(200, json={"id": "o", "state": "DOMAIN_ORDER_STATE_PROCESSING"})
    order = client.wait_for_domain_order("o", lambda o: o.state == m.DomainOrderState.PROCESSING, interval=0)
    assert order.state == m.DomainOrderState.PROCESSING
    with pytest.raises(WaitTimeoutError) as e:
        client.wait_for_domain_order("o", interval=0.01, timeout=0.05)
    assert e.value.last.state == m.DomainOrderState.PROCESSING
    assert "DOMAIN_ORDER_STATE_FAILED" in noderings.DOMAIN_ORDER_FINAL_STATES


def test_context_manager_closes_own_client() -> None:
    with NodeRings("t") as c:
        assert not c._http.is_closed
    assert c._http.is_closed


def test_models_are_exported() -> None:
    assert noderings.VirtualMachine is m.VirtualMachine
    with pytest.raises(AttributeError):
        _ = noderings.NoSuchThing  # type: ignore[attr-defined]
    vm = m.VirtualMachine(hostname="a", operation_status=m.OperationStatus.STARTED)
    assert vm.to_dict() == {"hostname": "a", "operationStatus": "OPERATION_STATUS_STARTED"}
    assert json.loads(vm.to_json()) == vm.to_dict()


# ---------------------------------------------------------------- async


async def test_async_basics(aclient: AsyncNodeRings, rec: Recorder) -> None:
    rec.responses = [err(503, 14), httpx.Response(200, json={"hostname": "ok"})]
    assert (await aclient.virtual_machine.get_virtual_machine("x")).hostname == "ok"
    rec.default = paged(150)
    ids = [vm.id async for vm in aclient.virtual_machine.list_virtual_machines_all()]
    assert len(ids) == 150
    rec.responses = [err(404, 5)]
    with pytest.raises(NotFoundError):
        await aclient.virtual_machine.get_virtual_machine("x")
    rec.default = lambda r: httpx.Response(200, json={"ok": True})
    assert await aclient.request("GET", "/v1/x") == {"ok": True}
    rec.responses = [httpx.ConnectError("down")]
    with pytest.raises(APIConnectionError):
        await aclient.dns_zone.create_dns_zone(name="x")


async def test_async_wait(aclient: AsyncNodeRings, rec: Recorder) -> None:
    statuses = iter(["OPERATION_STATUS_CREATED", "OPERATION_STATUS_STARTED"])
    rec.default = lambda r: httpx.Response(200, json={"id": "x", "operationStatus": next(statuses)})
    vm = await aclient.wait_for_virtual_machine_status("x", m.OperationStatus.STARTED, interval=0)
    assert vm.operation_status == m.OperationStatus.STARTED
    rec.default = lambda r: httpx.Response(200, json={"operationStatus": "OPERATION_STATUS_CREATED"})
    with pytest.raises(WaitTimeoutError):
        await aclient.wait_for_virtual_machine("x", lambda vm: False, interval=0.01, timeout=0.03)
    rec.default = lambda r: err(404, 5)
    await aclient.wait_for_virtual_machine_deleted("x", interval=0)
    states = iter(["DOMAIN_ORDER_STATE_PROCESSING", "DOMAIN_ORDER_STATE_FAILED"])
    rec.default = lambda r: httpx.Response(200, json={"id": "o", "state": next(states)})
    order = await aclient.wait_for_domain_order("o", interval=0)
    assert order.state == m.DomainOrderState.FAILED

    async def never(o: m.DomainOrder) -> bool:
        return False

    rec.default = lambda r: httpx.Response(200, json={"state": "DOMAIN_ORDER_STATE_PROCESSING"})
    with pytest.raises(WaitTimeoutError):
        await aclient.wait_for_domain_order("o", never, interval=0.01, timeout=0.03)
    async with AsyncNodeRings("t") as c:
        pass
    assert c._http.is_closed
