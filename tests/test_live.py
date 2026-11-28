"""Tests against the real NodeRings API.

They run only with ``pytest -m live`` and a token in ``NODERINGS_TOKEN``. They
create throwaway SSH keys, DNS zones and records, firewall rulesets and
cloud-init profiles, and delete them again. The virtual machine test is billed
(per hour on usage-billed plans) and runs only with ``NODERINGS_TEST_BILLED=1``
plus ``NODERINGS_TEST_PLAN_ID`` and ``NODERINGS_TEST_REGION_ID``.
"""

from __future__ import annotations

import base64
import contextlib
import os
import struct
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from noderings import APIError, AsyncNodeRings, NodeRings, NotFoundError
from noderings import models as m

from ._operations import OPERATIONS
from .test_operations import BY_ID

pytestmark = pytest.mark.live


def suffix() -> str:
    return uuid.uuid4().hex[:8]


@pytest.fixture(scope="module")
def live() -> Iterator[NodeRings]:
    if not os.environ.get("NODERINGS_TOKEN"):
        pytest.skip("NODERINGS_TOKEN not set")
    with NodeRings(user_agent="noderings-python-live-test", base_url=os.environ.get("NODERINGS_API_URL")) as c:
        yield c


def ssh_public_key() -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    raw = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    blob = b"".join(struct.pack(">I", len(p)) + p for p in (b"ssh-ed25519", raw))
    return "ssh-ed25519 " + base64.b64encode(blob).decode() + " noderings-python-test"


def unknown_fields(obj: Any, path: str = "") -> list[str]:
    """Fields the API sent that the models do not know: drift between the API and its description."""
    out: list[str] = []
    if isinstance(obj, m.Model):
        out += [f"{path}.{k}" for k in (obj.model_extra or {})]
        for name in type(obj).model_fields:
            out += unknown_fields(getattr(obj, name), f"{path}.{name}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:3]):
            out += unknown_fields(v, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for k, v in list(obj.items())[:3]:
            out += unknown_fields(v, f"{path}[{k!r}]")
    return out


def test_read_sweep(live: NodeRings) -> None:
    """Every GET that needs no ID: it decodes, and the API sends no fields the models lack."""
    counts: dict[str, int] = {}
    drift: list[str] = []
    for service, method, oid in OPERATIONS:
        path, http, _ = BY_ID[oid]
        if http != "GET" or "{" in path:
            continue
        try:
            res = getattr(getattr(live, service), method)()
        except APIError as e:
            counts[f"HTTP {e.status_code}"] = counts.get(f"HTTP {e.status_code}", 0) + 1
            assert e.status_code < 500 or e.status_code == 501, f"{service}.{method}: {e}"
            continue
        counts["ok"] = counts.get("ok", 0) + 1
        drift += [f"{service}.{method}: {f}" for f in unknown_fields(res)]
    print("GET operations without an ID:", counts)
    for d in sorted(drift):
        print("spec drift:", d)
    assert counts.get("ok", 0) >= 20


def test_organization_and_catalog(live: NodeRings) -> None:
    org = live.organization.get_organization()
    assert org.organization and org.organization.id
    distros = live.metadata.list_distros()
    assert any(d.distro == m.Distro.UBUNTU_26_04 for d in distros.distros)
    regions = live.marketplace.list_available_regions(filter_asset_type=m.AssetType.VM)
    assert regions.regions
    r = regions.regions[0]
    plans = live.marketplace.list_available_plans(
        filter_asset_type=m.AssetType.VM, filter_country=r.country, filter_city=r.city
    )
    assert plans.plans
    offers = live.marketplace.list_providers(
        filter_plan_code=plans.plans[0].plan_code, filter_country=r.country, filter_city=r.city, page_size=10
    )
    assert offers.providers
    print(
        f"{len(distros.distros)} distros; {len(regions.regions)} regions; plan {plans.plans[0].plan_code} "
        f"in {r.city} has {len(offers.providers)} offers"
    )


def test_ssh_key(live: NodeRings) -> None:
    name = "noderings-python-test-" + suffix()
    created = live.ssh_key.create_ssh_key(name=name, public_key=ssh_public_key())
    assert created.ssh_key
    key_id = created.ssh_key.id
    try:
        assert live.ssh_key.get_ssh_key(key_id).ssh_key.name == name  # type: ignore[union-attr]
        ids = [k.id for k in live.ssh_key.list_ssh_keys_all(page_size=1)]  # one per page: tests paging
        assert key_id in ids
        live.ssh_key.delete_ssh_key(key_id)
        with pytest.raises(NotFoundError):
            live.ssh_key.get_ssh_key(key_id)
    finally:
        with contextlib.suppress(NotFoundError):
            live.ssh_key.delete_ssh_key(key_id)


def check_records(live: NodeRings, zone_id: str) -> None:
    name = "sdk-" + suffix()
    try:
        a = live.dns_record.upsert_dns_record(
            zone_id, record=m.DNSRecord(name=name, type="A", ttl=300, rdata=["203.0.113.10", "203.0.113.11"])
        )
        assert sorted(a.rdata) == ["203.0.113.10", "203.0.113.11"]
        live.dns_record.upsert_dns_record(
            zone_id, record={"name": name, "type": "TXT", "ttl": 300, "rdata": ['"made by noderings-python"']}
        )
        listed = live.dns_record.list_dns_records(zone_id, name=name)
        assert {r.type for r in listed.records if r.name == name} == {"A", "TXT"}
        for typ in ("A", "TXT"):
            live.dns_record.delete_dns_record(zone_id, name=name, type=typ)
        assert not [r for r in live.dns_record.list_dns_records(zone_id, name=name).records if r.name == name]
    finally:
        for typ in ("A", "TXT"):
            with contextlib.suppress(APIError):
                live.dns_record.delete_dns_record(zone_id, name=name, type=typ)


def test_dns_zone(live: NodeRings) -> None:
    created = live.dns_zone.create_dns_zone(name=f"noderings-python-{suffix()}.com")
    assert created.zone
    zone_id = created.zone.id
    try:
        assert created.zone.assigned_nameservers
        check_records(live, zone_id)
    finally:
        live.dns_zone.delete_dns_zone(zone_id, force=True)
    with pytest.raises(NotFoundError):
        live.dns_zone.get_dns_zone(zone_id)


def test_dns_records_in_existing_zone(live: NodeRings) -> None:
    zone_id = os.environ.get("NODERINGS_TEST_ZONE_ID")
    if not zone_id:
        pytest.skip("NODERINGS_TEST_ZONE_ID not set")
    check_records(live, zone_id)


def test_firewall(live: NodeRings) -> None:
    rs = live.firewall.create_firewall_rule_set(ruleset={"name": "noderings-python-test-" + suffix()})
    assert rs.ruleset
    rs_id = rs.ruleset.id
    try:
        rule = live.firewall.create_firewall_rule(
            rs_id,
            rule=m.FirewallRuleInput(
                action=m.FirewallAction.ACCEPT,
                direction=m.FirewallDirection.INGRESS,
                protocol=m.FirewallProtocol.TCP,
                destination_ports="22",
                source=m.FirewallRuleSource(ips=m.FirewallRuleIPs(ips=["203.0.113.0/24"])),
            ),
        )
        rules = list(live.firewall.list_firewall_rules_all(rs_id))
        assert len(rules) == 1 and rules[0].rule and rules[0].rule.destination_ports == "22"
        assert rules[0].rule.protocol is m.FirewallProtocol.TCP
        renamed = live.firewall.update_firewall_rule_set(
            rs_id, ruleset={"name": "noderings-python-renamed-" + suffix()}
        )
        assert renamed.name.startswith("noderings-python-renamed-")
        assert rule.rule
        live.firewall.delete_firewall_rule(rule.rule.id)
    finally:
        live.firewall.delete_firewall_rule_set(rs_id, force=True)


def test_cloud_init_user_data(live: NodeRings) -> None:
    p = live.cloud_init_user_data.create_cloud_init_user_data(
        name="noderings-python-test-" + suffix(),
        user_data="#cloud-config\npackages: [htop]\n",
        description="noderings-python live test",
    )
    try:
        u = live.cloud_init_user_data.update_cloud_init_user_data(
            p.id, name=p.name, user_data="#cloud-config\npackages: [htop, jq]\n"
        )
        assert "jq" in u.user_data
    finally:
        live.cloud_init_user_data.delete_cloud_init_user_data(p.id)


async def test_async_reads() -> None:
    if not os.environ.get("NODERINGS_TOKEN"):
        pytest.skip("NODERINGS_TOKEN not set")
    async with AsyncNodeRings(base_url=os.environ.get("NODERINGS_API_URL")) as c:
        org = await c.organization.get_organization()
        assert org.organization and org.organization.id
        keys = [k async for k in c.ssh_key.list_ssh_keys_all(page_size=2)]
        assert isinstance(keys, list)
        with pytest.raises(NotFoundError):
            await c.virtual_machine.get_virtual_machine(str(uuid.uuid4()))


def test_virtual_machine_lifecycle(live: NodeRings) -> None:
    """Billed: create, wait, stop, start, restart, tags, snapshot, firewall, delete."""
    if os.environ.get("NODERINGS_TEST_BILLED") != "1":
        pytest.skip("NODERINGS_TEST_BILLED=1 not set")
    plan_id, region_id = os.environ.get("NODERINGS_TEST_PLAN_ID"), os.environ.get("NODERINGS_TEST_REGION_ID")
    if not plan_id or not region_id:
        pytest.skip("NODERINGS_TEST_PLAN_ID and NODERINGS_TEST_REGION_ID not set")
    wait = float(os.environ.get("NODERINGS_TEST_VM_TIMEOUT", "900"))
    cleanup: list[Any] = []
    key = live.ssh_key.create_ssh_key(name="noderings-python-vm-" + suffix(), public_key=ssh_public_key())
    assert key.ssh_key
    cleanup.append(lambda: live.ssh_key.delete_ssh_key(key.ssh_key.id))  # type: ignore[union-attr]
    hostname = "noderings-python-" + suffix()
    start = time.monotonic()
    vm_id = ""
    try:
        created = live.virtual_machine.create_virtual_machine(
            hostname=hostname,
            plan_id=plan_id,
            region_id=region_id,
            distro=m.Distro.UBUNTU_26_04,
            ssh_key_ids=[key.ssh_key.id],
            tags=["noderings-python-test"],
        )
        assert created.virtual_machine
        vm_id = created.virtual_machine.id
        print(f"created {hostname} ({vm_id})")

        vm = live.wait_for_virtual_machine_status(vm_id, m.OperationStatus.STARTED, timeout=wait)
        print(f"started after {time.monotonic() - start:.0f}s, IPv4 {bool(vm.ipv4)}, IPv6 {bool(vm.ipv6)}")
        assert vm.hostname == hostname and vm.ipv4

        assert any(v.id == vm_id for v in live.virtual_machine.list_virtual_machines_all())

        live.virtual_machine.stop_virtual_machine(vm_id)
        live.wait_for_virtual_machine_status(vm_id, m.OperationStatus.STOPPED, timeout=wait)
        live.virtual_machine.start_virtual_machine(vm_id)
        live.wait_for_virtual_machine_status(vm_id, m.OperationStatus.STARTED, timeout=wait)
        live.virtual_machine.restart_virtual_machine(vm_id)
        live.wait_for_virtual_machine_status(
            vm_id, m.OperationStatus.STARTED, m.OperationStatus.RESTARTED, timeout=wait
        )
        print(f"stop, start and restart done after {time.monotonic() - start:.0f}s")

        tagged = live.virtual_machine.update_virtual_machine(
            vm_id, add_tags=["sdk"], remove_tags=["noderings-python-test"]
        )
        assert tagged.tags == ["sdk"]

        snap = live.snapshot.create_snapshot(vm_id, description="noderings-python test")
        assert snap.snapshot
        assert list(live.snapshot.list_snapshots_all(vm_id))
        try:
            live.snapshot.delete_snapshot(vm_id, snap.snapshot.id)
        except APIError as e:
            if not e.is_busy:
                raise

        rs = live.firewall.create_firewall_rule_set(ruleset={"name": "noderings-python-vm-" + suffix()})
        assert rs.ruleset
        rs_id = rs.ruleset.id
        cleanup.append(lambda: live.firewall.delete_firewall_rule_set(rs_id, force=True))
        live.virtual_machine.attach_vm_firewall(vm_id, ruleset_id=rs_id)
        assert live.virtual_machine.get_virtual_machine(vm_id).firewall_ruleset_id == rs_id

        live.virtual_machine.delete_virtual_machine(vm_id)
        live.wait_for_virtual_machine_deleted(vm_id, timeout=wait)
        print(f"whole lifecycle took {time.monotonic() - start:.0f}s")
        vm_id = ""
    finally:
        if vm_id:
            try:
                live.virtual_machine.delete_virtual_machine(vm_id)
                live.wait_for_virtual_machine_deleted(vm_id, timeout=300)
            except APIError as e:
                print("cleanup: delete VM:", e)
        for fn in reversed(cleanup):
            for _ in range(10):
                try:
                    fn()
                    break
                except NotFoundError:
                    break
                except APIError as e:
                    if not e.is_busy:
                        print("cleanup:", e)
                        break
                    time.sleep(10)
