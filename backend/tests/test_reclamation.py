"""Reclamation & Warnings: the rules (services/reclamation.py), first-seen tracking, the
resource-reclamation job and the delete endpoints."""
from __future__ import annotations

import asyncio
from collections import Counter
from types import SimpleNamespace as NS

import pytest
from openstack import exceptions as os_exc

from app.services import db
from app.services import reclamation as r
from tests.conftest import CSRF


def srv(id, status="ACTIVE", **kw):
    return {"id": id, "name": kw.pop("name", id), "status": status, "task_state": None,
            "project_id": "p1", "user_id": "u1", "host": "svc-a", "hypervisor_hostname": "hypA",
            "image_id": None, "vcpus": 2, "ram_mb": 2048, "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z", **kw}


def vol(id, status="available", attachments=(), **kw):
    return {"id": id, "name": id, "size": 10, "status": status, "volume_type": "ceph",
            "availability_zone": "nova", "is_bootable": False, "description": "",
            "project_id": "p1", "attachments": [{"server_id": s} for s in attachments],
            "image_id": None, "glance_image_id": None, "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z", **kw}


def port(id, owner="", device="", net="n1", ips=("10.0.0.5",), allowed=(), **kw):
    return {"id": id, "name": kw.pop("name", ""), "status": "DOWN", "device_owner": owner,
            "device_id": device, "network_id": net, "project_id": "p1", "fixed_ips": list(ips),
            "subnet_ids": ["s1"], "allowed_ips": list(allowed),
            "created_at": "2026-10-01T00:00:00Z", "updated_at": "2026-10-02T00:00:00Z", **kw}


# ── Compute ──────────────────────────────────────────────────────────────────────

def test_stopped_servers_carry_attached_disk():
    out = r.stopped_servers([srv("a", "SHUTOFF"), srv("b")], [vol("v", "in-use", ["a"])])
    assert [s["id"] for s in out] == ["a"]
    assert out[0]["attached_disk_gb"] == 10 and out[0]["since_hint"] == "2026-10-01T00:00:00Z"


def test_is_idle_needs_cpu_data_and_every_metric_under():
    assert r.is_idle(1, 100, 0.1, 5, 10240, 1)
    assert not r.is_idle(None, 0, 0, 5, 10240, 1)
    assert not r.is_idle(6, 0, 0, 5, 10240, 1)
    assert not r.is_idle(1, 20000, 0, 5, 10240, 1)
    assert not r.is_idle(1, 0, 3, 5, 10240, 1)
    assert r.is_idle(1, None, None, 5, 10240, 1)


def test_idle_servers_skip_stopped_and_young_vms():
    th = {"cpu_pct": 5, "net_kbps": 10, "iops": 1, "window_start": "2026-10-20T00:00:00"}
    stats = {i: {"cpu_pct": 1, "net_bps": 10, "iops": 0} for i in "abc"}
    servers = [srv("a"), srv("b", "SHUTOFF"), srv("c", created_at="2026-11-01T00:00:00Z")]
    assert [s["id"] for s in r.idle_servers(servers, stats, th)] == ["a"]


def dom(domain, hyp="h1", **kw):
    return {"domain": domain, "hypervisor_id": hyp, "instance_name": domain, **kw}


def test_orphans_unknown_and_missing():
    host_of = {"svc-a": "h1", "hypA": "h1", "svc-b": "h2"}
    servers = [srv("a"), srv("b"), srv("c", host="svc-b"), srv("d", task_state="migrating")]
    domains = [dom("a"), dom("x"), dom("b", "h2")]
    out = r.orphaned_vms(servers, domains, {"h1", "h2"}, host_of, {"p1"}, set())
    out = {o["id"]: o for o in out}
    assert out["x"]["kind"] == "unknown"
    assert out["b"]["kind"] == "missing" and "another" in out["b"]["reason"]
    assert out["c"]["kind"] == "missing" and "doesn't run" in out["c"]["reason"]
    assert "a" not in out and "d" not in out


def test_orphans_only_compare_hosts_that_answered():
    out = r.orphaned_vms([srv("a")], [dom("x", "h2")], {"h9"}, {"svc-a": "h1"}, {"p1"}, set())
    assert out == []
    # no libvirt data at all: only owner checks
    assert r.orphaned_vms([srv("a")], None, None, {}, {"p1"}, set()) == []


def test_orphans_owner_deleted_merges_into_one_row():
    servers = [srv("a", project_id="gone"), srv("b", user_id="u9")]
    out = r.orphaned_vms(servers, [dom("a"), dom("b")], {"h1"}, {"svc-a": "h1"}, {"p1"},
                         {"u9"})
    by = {o["id"]: o for o in out}
    assert by["a"]["kind"] == "owner_deleted"
    assert by["a"]["reason"] == "Its project no longer exists"
    assert by["b"]["kind"] == "owner_deleted"
    out = r.orphaned_vms([srv("c", project_id="gone")], [], {"h1"}, {"svc-a": "h1"}, {"p1"}, set())
    assert len(out) == 1 and out[0]["kind"] == "missing"
    assert "project no longer exists" in out[0]["reason"]


def test_empty_server_groups():
    groups = [{"id": "g1", "name": "a", "policy": "affinity", "project_id": "p", "members": []},
              {"id": "g2", "name": "b", "policy": "affinity", "project_id": "p", "members": ["s"]}]
    assert [g["id"] for g in r.empty_server_groups(groups)] == ["g1"]


# ── Storage ──────────────────────────────────────────────────────────────────────

def test_unattached_volumes_and_glance_store_volumes():
    vols = [vol("v1"), vol("v2", "in-use", ["a"]), vol("store", glance_image_id="img1"),
            vol("leak", glance_image_id="gone")]
    out = r.unattached_volumes(vols, {"gone"})
    assert [v["id"] for v in out] == ["v1", "leak"]
    assert out[1]["kind"] == "image_store" and out[1]["glance_image_id"] == "gone"
    # Only an image Glance confirmed deleted: missing from the image list isn't enough
    assert [v["id"] for v in r.unattached_volumes(vols)] == ["v1"]


def test_store_volumes_of_images_pcd_ops_cant_see_are_never_checked():
    """PCD's Glance lists PCD Ops public, shared and its own project's images, not another
    tenant's private ones: their store volumes (in `services`) back live images."""
    mine = {"id": "i-svc", "visibility": "private", "owner": "svc"}
    shared = {"id": "i-sh", "visibility": "shared", "owner": "vdi"}
    vols = [vol("own-leak", glance_image_id="a", glance_image_owner="svc"),
            vol("vdi-store", glance_image_id="b", glance_image_owner="vdi"),
            vol("no-owner", glance_image_id="c"),
            vol("listed", glance_image_id="i-svc", glance_image_owner="svc"),
            vol("attached", "in-use", ["s"], glance_image_id="d", glance_image_owner="svc")]
    assert not r.sees_all_images([mine, shared], "svc")
    assert r.store_images_to_check(vols, {"i-svc"}, "svc", False) == {"a"}
    other = {"id": "i-vdi", "visibility": "private", "owner": "vdi"}
    assert r.sees_all_images([mine, other], "svc")
    assert r.store_images_to_check(vols, {"i-svc", "i-vdi"}, "svc", True) == {"a", "b", "c"}
    assert not r.sees_all_images([other], None)
    assert r.store_images_to_check(vols, set(), None, False) == set()


def test_image_use_counts_vms_volumes_and_libvirt_roots():
    use = r.image_use([srv("a", image_id="i1")], [vol("v", image_id="i2")],
                      [{"domain": "z", "root_type": "image", "root_uuid": "i3"},
                       {"domain": "a", "root_type": "image", "root_uuid": "i1"}])
    assert use == {"i1": {"vms": 1, "volumes": 0}, "i2": {"vms": 0, "volumes": 1},
                   "i3": {"vms": 1, "volumes": 0}}
    images = [{"id": i, "name": i, "owner": "p1"} for i in ("i1", "i2", "i3", "i4")]
    assert [i["id"] for i in r.unused_images(images, use)] == ["i4"]


# ── Network ──────────────────────────────────────────────────────────────────────

def test_orphaned_ports():
    ports = [port("unbound"), port("vip", ips=["10.0.0.9"]),
             port("holder", owner="compute:nova", device="s1", allowed=["10.0.0.9"]),
             port("gone", owner="compute:lab01", device="s-deleted"),
             port("rif", owner="network:router_interface", device="r-deleted"),
             port("dhcp", owner="network:dhcp", device="dhcp-x")]
    out = {p["id"]: p["kind"] for p in r.orphaned_ports(ports, {"s1"}, {"r1"})}
    assert out == {"unbound": "unbound", "gone": "vm_gone", "rif": "router_gone"}


def test_unused_networks_count_consumers_only():
    nets = [{"id": n, "name": n, "project_id": "p", "shared": False, "external": ext,
             "subnet_ids": ["s"], "created_at": None} for n, ext in
            (("used", False), ("empty", False), ("ext", True), ("lb", False))]
    ports = [port("p1", owner="compute:nova", device="s", net="used"),
             port("p2", owner="network:dhcp", device="d", net="empty"),
             port("p3", owner="network:router_interface", device="r1", net="empty"),
             port("p4", owner="Octavia", device="lb", net="lb")]
    out = r.unused_networks(nets, ports)
    assert [n["id"] for n in out] == ["empty"] and out[0]["routers"] == ["r1"]


def test_unused_routers():
    routers = [{"id": i, "name": i, "status": "ACTIVE", "project_id": "p", "gateway": True}
               for i in ("bare", "busy", "idle", "fip")]
    ports = [port("a", owner="network:router_interface", device="busy", net="vmnet"),
             port("b", owner="compute:nova", device="s", net="vmnet"),
             port("c", owner="network:router_interface_distributed", device="idle", net="empty")]
    fips = [{"router_id": "fip"}]
    out = {x["id"]: x["reason"] for x in r.unused_routers(routers, ports, fips)}
    assert out == {"bare": "no interfaces", "idle": "its networks have no VMs"}


# ── Network objects of deleted tenants ────────────────────────────────────────────

GONE = "47537b53037a4c369c84b85466a735f2"


def net(id, project=GONE, external=False, shared=False, **kw):
    return {"id": id, "name": kw.pop("name", id), "project_id": project, "shared": shared,
            "external": external, "subnet_ids": [], "network_type": "vlan",
            "physical_network": "vmnetwork", "segmentation_id": 20, "created_at": None, **kw}


def deleted_owner(**kw):
    args = {"gone": {GONE}, "networks": [], "subnets": [], "routers": [], "ports": [],
            "security_groups": [], "fips": [], "rbac": [], "servers": [], **kw}
    return r.deleted_owner_network(**args)


def test_external_network_of_deleted_tenant_a_live_router_uses_is_in_use():
    """The lab case: provider-net-vlan20's tenant was deleted; vdi-router (tenant vdi) has
    its gateway on it, and an RBAC rule opens it to every tenant."""
    out = deleted_owner(
        networks=[net("wan", external=True, name="provider-net-vlan20")],
        subnets=[{"id": "s", "name": "provider-net-subnet", "network_id": "wan",
                  "project_id": GONE, "cidr": "172.20.0.0/24", "gateway_ip": "172.20.0.1",
                  "pools": ["172.20.0.100–172.20.0.199"], "created_at": None}],
        routers=[{"id": "rt", "name": "vdi-router", "status": "ACTIVE", "project_id": "vdi",
                  "gateway": True, "gateway_network_id": "wan"}],
        ports=[port("gw", owner="network:router_gateway", device="rt", net="wan",
                    ips=["172.20.0.192"], status="ACTIVE", project_id=""),
               port("md", owner="network:distributed", device="ovnmeta", net="wan",
                    ips=["172.20.0.100"], project_id=GONE)],
        rbac=[{"id": "x", "object_id": "wan", "object_type": "network",
               "action": "access_as_external", "target_project_id": "*"}])
    assert len(out) == 1   # the subnet and ports are shown under the network, not again
    n = out[0]
    assert (n["resource"], n["verdict"], n["segmentation_id"]) == ("network", "in_use", 20)
    assert n["evidence"] == "external network; a live tenant's router"
    assert n["rbac"] == [{"action": "access_as_external", "target_project_id": "*"}]
    assert n["subnets"][0]["cidr"] == "172.20.0.0/24"
    assert [(d["kind"], d["name"], d["project_id"], d["ips"]) for d in n["dependents"]] == [
        ("router_gateway", "vdi-router", "vdi", ["172.20.0.192"])]
    assert '"undefined"' in n["reason"] and "can't change a network's owner" in n["remediation"]


def test_deleted_tenant_network_with_only_dhcp_and_metadata_is_orphaned():
    out = deleted_owner(networks=[net("n")],
                        ports=[port("d", owner="network:dhcp", device="x", net="n",
                                    status="ACTIVE", project_id=GONE),
                               port("m", owner="network:distributed", device="y", net="n",
                                    project_id=GONE)])
    assert [(i["verdict"], i["evidence"], i["dependents"]) for i in out] == [
        ("orphaned", "nothing uses it", [])]
    # an unbound leftover port doesn't make it in use either
    out = deleted_owner(networks=[net("n")], ports=[port("u", net="n", project_id=GONE)])
    assert (out[0]["verdict"], out[0]["evidence"]) == ("orphaned", "not attached to anything")


def test_vm_port_is_in_use_while_its_vm_exists_even_stopped():
    def verdict(servers):
        return deleted_owner(networks=[net("n")], servers=servers,
                             ports=[port("p", owner="compute:nova", device="vm", net="n",
                                         project_id=GONE)])[0]
    stopped = verdict([srv("vm", status="SHUTOFF", name="db", project_id=GONE)])
    assert (stopped["verdict"], stopped["evidence"]) == ("in_use", "VM db exists (SHUTOFF)")
    gone = verdict([])
    assert (gone["verdict"], gone["evidence"]) == ("orphaned", "its VM is gone")


def test_deleted_tenants_idle_router_does_not_keep_its_network_in_use():
    """A deleted tenant's router on its own network: both orphaned, cleaned up in one go."""
    out = {i["id"]: i for i in deleted_owner(
        networks=[net("n")],
        routers=[{"id": "rt", "name": "old", "status": "ACTIVE", "project_id": GONE,
                  "gateway": True, "gateway_network_id": "ext"}],
        ports=[port("if", owner="network:router_interface", device="rt", net="n",
                    status="ACTIVE", project_id=GONE),
               port("vmp", owner="compute:nova", device="vm-gone", net="n", project_id=GONE)])}
    assert (out["n"]["verdict"], out["rt"]["verdict"]) == ("orphaned", "orphaned")
    assert out["rt"]["evidence"] == "no VMs on n"


def test_live_tenants_objects_are_never_listed():
    out = deleted_owner(networks=[net("n", project="live")],
                        routers=[{"id": "r", "name": "r", "status": "ACTIVE",
                                  "project_id": "live", "gateway": False}],
                        security_groups=[{"id": "g", "name": "default", "project_id": "live"}])
    assert out == []


def test_security_groups_in_use_referenced_or_blocked():
    sgs = [{"id": "named", "name": "web", "project_id": GONE},
           {"id": "rule-ref", "name": "db", "project_id": GONE},
           {"id": "live-sg", "name": "app", "project_id": "live", "remote_group_ids": ["rule-ref"]},
           {"id": "stuck", "name": "old", "project_id": GONE},
           {"id": "idle", "name": "default", "project_id": GONE}]
    ports = [port("vmp", owner="compute:nova", device="vm1", net="x", project_id="live",
                  security_group_ids=["named"]),
             port("leftover", owner="compute:nova", device="vm-gone", net="x", project_id="live",
                  security_group_ids=["stuck"])]
    out = {i["id"]: i for i in deleted_owner(
        security_groups=sgs, ports=ports, servers=[srv("vm1", name="web1", project_id="live")])}
    assert (out["named"]["verdict"], out["named"]["evidence"]) == (
        "in_use", "VM web1 exists (ACTIVE)")
    assert (out["rule-ref"]["verdict"], out["rule-ref"]["evidence"]) == (
        "in_use", "a rule of group app names it")
    assert (out["stuck"]["verdict"], out["stuck"]["blocked"]) == (
        "orphaned", "1 orphaned port still have it: clean those up first")
    assert (out["idle"]["verdict"], out["idle"]["blocked"]) == ("orphaned", None)


def test_deleted_tenant_router_port_and_floating_ip():
    servers = [srv("vm1", name="web", project_id="live")]
    ports = [port("if", owner="network:router_interface", device="rt", net="vmnet",
                  project_id=GONE),
             port("vmp", owner="compute:nova", device="vm1", net="vmnet", status="ACTIVE",
                  project_id="live"),
             port("stray", owner="compute:nova", device="vm-x", net="vmnet", project_id=GONE)]
    out = {i["id"]: i for i in deleted_owner(
        networks=[net("vmnet", project="live")], servers=servers, ports=ports,
        routers=[{"id": "rt", "name": "old-router", "status": "ACTIVE", "project_id": GONE,
                  "gateway": False}],
        fips=[{"id": "f1", "floating_ip_address": "203.0.113.5", "project_id": GONE,
               "port_id": None, "router_id": "rt"}])}
    assert set(out) == {"rt", "stray", "f1"}   # "if" is under its router
    assert (out["rt"]["verdict"], out["rt"]["evidence"]) == (
        "in_use", "VMs on vmnet route through it")   # a live tenant's VM goes through it
    assert [(d["kind"], d["vms"]) for d in out["rt"]["dependents"] if d["kind"] == "network"] \
        == [("network", 1)]
    assert (out["f1"]["verdict"], out["stray"]["verdict"]) == ("orphaned", "orphaned")
    # in use first, then in cleanup order
    assert [(i["verdict"], i["resource"]) for i in out.values()] == [
        ("in_use", "router"), ("orphaned", "floating_ip"), ("orphaned", "port")]


def test_deleted_tenants_count_what_they_left():
    out = r.deleted_tenants({GONE, "empty-gone"}, {
        "networks": Counter({GONE: 1, "live": 4}), "ports": Counter({GONE: 2}),
        "VMs": Counter()})
    assert [(t["id"], t["owns"], t["total"]) for t in out] == [
        (GONE, {"networks": 1, "ports": 2}, 3)]
    assert out[0]["reason"] == "Deleted from Keystone; still owns 1 network, 2 ports"


# ── Tenants ──────────────────────────────────────────────────────────────────────

def test_empty_tenants_never_admin_and_mark_system():
    projects = [{"id": i, "name": n, "enabled": True} for i, n in
                (("a", "admin"), ("s", "service"), ("t", "tenant-x"), ("u", "used"))]
    out = r.empty_tenants(projects, Counter({"u": 3}), Counter({"t": 2}))
    assert [(p["name"], p["system"], p["role_assignments"]) for p in out] == [
        ("service", True, 0), ("tenant-x", False, 2)]


# ── First-seen tracking and ages ─────────────────────────────────────────────────

def test_seen_update_keeps_first_seen_and_forgets_dropped():
    first = db.seen_update("k", ["a", "b"])
    again = db.seen_update("k", ["a", "c"])
    assert again["a"] == first["a"] and "b" not in again and "c" in again
    assert db.seen_get("k") == again
    assert db.seen_update("k", []) == {}


def test_earliest():
    assert r.earliest("2026-11-06T10:00:00.5", "2026-10-01T00:00:00Z") == "2026-10-01T00:00:00"
    assert r.earliest(None, None) is None


# ── The resource-reclamation job uses the same rules ─────────────────────────────

def test_job_uses_unattached_time_not_age(monkeypatch):
    from app.agent import jobs

    def server(id, status, updated):
        return NS(id=id, name=id, status=status, task_state=None, project_id="p1", user_id="u",
                  compute_host="h", hypervisor_hostname="h", image=None,
                  flavor={"vcpus": 1, "ram": 512}, created_at="2025-01-01T00:00:00Z",
                  updated_at=updated)

    def volume(id, updated, meta=None):
        return NS(id=id, name=id, size=5, status="available", volume_type="t",
                  availability_zone="nova", is_bootable=False, description="", project_id="p1",
                  attachments=[], volume_image_metadata=None, metadata=meta or {},
                  created_at="2025-01-01T00:00:00Z", updated_at=updated)

    conn = NS(
        compute=NS(servers=lambda **kw: [server("old", "SHUTOFF", "2025-06-01T00:00:00Z"),
                                         server("new", "SHUTOFF", "2099-01-01T00:00:00Z"),
                                         server("on", "ACTIVE", "2025-06-01T00:00:00Z")]),
        block_storage=NS(volumes=lambda **kw: [
            volume("detached-long-ago", "2025-06-01T00:00:00Z"),
            volume("detached-today", "2099-01-01T00:00:00Z"),        # old volume, fresh detach
            volume("store", "2025-06-01T00:00:00Z", {"glance_image_id": "i"})]),
    )
    monkeypatch.setattr(jobs, "get_connection", lambda: conn)
    res = asyncio.run(jobs._run_resource_reclamation({"dry_run": True}))
    assert [v["name"] for v in res["vms_actioned"]] == ["old"]
    assert [v["name"] for v in res["volumes_deleted"]] == ["detached-long-ago"]


def test_job_deletes_newer_categories_only_when_set_and_still_unused(monkeypatch):
    from app.agent import jobs

    old, new = "2025-06-01T00:00:00", "2099-01-01T00:00:00"
    db.cache_set("reclamation:candidates", {
        "unused_floating_ips": [{"id": "f-old", "name": "1.2.3.4", "since": old},
                                {"id": "f-new", "name": "1.2.3.5", "since": new},
                                {"id": "f-used-now", "name": "1.2.3.6", "since": old}],
        "orphaned_ports": [{"id": "p-old", "name": "p", "since": old, "project_id": "p1"}],
        "empty_server_groups": [{"id": "g-old", "name": "g", "since": old}],
        "unused_images": [{"id": "i-private", "name": "mine", "since": old},
                          {"id": "i-public", "name": "shared", "since": old}],
    })

    def ip(id, port=None):
        return NS(id=id, floating_ip_address=id, project_id="p1", port_id=port, router_id=None,
                  floating_network_id="ext", created_at=None,
                  updated_at=old)

    def image(id, visibility):
        return NS(id=id, name=id, visibility=visibility, status="active", size=1, owner="p1",
                  is_protected=False, created_at=old, updated_at=old)

    deleted = []
    conn = NS(
        compute=NS(servers=lambda **kw: [],
                   server_groups=lambda **kw: [NS(id="g-old", name="g", project_id="p1",
                                                  policy="anti-affinity", policies=None,
                                                  member_ids=[])],
                   get_server_group=lambda i: NS(id=i, name="g", project_id="p1",
                                                 policy="anti-affinity", policies=None,
                                                 member_ids=[]),
                   delete_server_group=lambda i: deleted.append(i)),
        block_storage=NS(volumes=lambda **kw: []),
        network=NS(ips=lambda: [ip("f-old"), ip("f-new"), ip("f-used-now", port="x")],
                   ports=lambda: [NS(id="p-old", name="p", status="DOWN", device_owner="",
                                     device_id="", network_id="n", project_id="p1",
                                     fixed_ips=[], allowed_address_pairs=[], security_group_ids=[],
                                     created_at=old, updated_at=old)],
                   routers=lambda: [],
                   delete_ip=lambda i: deleted.append(i), delete_port=lambda i: deleted.append(i)),
        image=NS(images=lambda: [image("i-private", "private"), image("i-public", "public")],
                 delete_image=lambda i: deleted.append(i)),
    )
    monkeypatch.setattr(jobs, "get_connection", lambda: conn)

    # Not set: the job leaves them alone, as before
    res = asyncio.run(jobs._run_resource_reclamation({"dry_run": False}))
    assert res["deleted"] == {} and deleted == []

    cfg = {"dry_run": False, "unused_floating_ips_days": 30, "orphaned_ports_days": 30,
           "empty_server_groups_days": 30, "unused_images_days": 30}
    res = asyncio.run(jobs._run_resource_reclamation(cfg))
    # f-new is too recent, f-used-now got a port since the collection, i-public is public
    assert sorted(deleted) == ["f-old", "g-old", "i-private", "p-old"]
    assert [d["name"] for d in res["deleted"]["unused_floating_ips"]] == ["1.2.3.4"]
    assert "1 orphaned port(s) >30d" in res["summary"]

    deleted.clear()
    asyncio.run(jobs._run_resource_reclamation({**cfg, "dry_run": True}))
    assert deleted == []


# ── API ──────────────────────────────────────────────────────────────────────────

def test_candidates_503_until_collected(admin):
    assert admin.get("/api/reclamation/candidates").status_code == 503
    db.cache_set("reclamation:candidates", {"stopped_servers": [], "notes": {}})
    assert admin.get("/api/reclamation/candidates").json()["notes"] == {}


@pytest.fixture
def fake_conn():
    from app.main import app
    from app.services.openstack import user_connection
    calls: list = []

    class Net:
        def get_port(self, i):
            return NS(name="", fixed_ips=[{"ip_address": "10.0.0.5"}])

        def delete_port(self, i):
            calls.append(("delete_port", i))

        def get_router(self, i):
            return NS(id=i, name="r1", external_gateway_info={"network_id": "ext"})

        def ports(self, device_id=None, network_id=None):
            if device_id:
                return [NS(id="if1", device_owner="network:router_interface"),
                        NS(id="gw", device_owner="network:router_gateway")]
            return [NS(id="d", name="", device_owner="network:dhcp"),
                    NS(id="vmport", name="web", device_owner="compute:nova")]

        def remove_interface_from_router(self, r, port_id):
            calls.append(("remove_interface", port_id))

        def update_router(self, r, **kw):
            calls.append(("update_router", kw))

        def delete_router(self, r):
            calls.append(("delete_router", r.id))

        def get_network(self, i):
            return NS(name="busy")

        def delete_network(self, i):
            raise os_exc.ConflictException("in use")

    class Image:
        def get_image(self, i):
            if i.startswith("gone"):
                raise os_exc.ResourceNotFound("No image")
            return NS(name=i, is_protected=i == "locked")

        def delete_image(self, i):
            calls.append(("delete_image", i))

    class Compute:
        def get_server_group(self, i):
            return NS(name="grp", member_ids=["vm1", "vm2"] if i == "busy" else [])

        def delete_server_group(self, i):
            raise os_exc.ResourceNotFound("No server group")

    class Storage:
        meta = {"plain": {}, "store": {"glance_image_id": "live"},
                "leak": {"glance_image_id": "gone1"}, "stale": {"glance_image_id": "gone2"}}

        def get_volume(self, i):
            return NS(name=i, metadata=self.meta[i])

        def delete_volume(self, i):
            calls.append(("delete_volume", i))

    conn = NS(network=Net(), image=Image(), compute=Compute(), block_storage=Storage())
    app.dependency_overrides[user_connection] = lambda: conn
    yield calls
    app.dependency_overrides.pop(user_connection, None)


def test_delete_endpoints(admin, fake_conn):
    assert admin.delete("/api/reclamation/ports/p1", headers=CSRF).json() == {"deleted": "p1"}
    assert admin.delete("/api/reclamation/routers/r1", headers=CSRF).status_code == 200
    assert fake_conn[1:] == [("remove_interface", "if1"),
                             ("update_router", {"external_gateway_info": {}}),
                             ("delete_router", "r1")]
    r409 = admin.delete("/api/reclamation/networks/n1", headers=CSRF)
    assert r409.status_code == 409 and "web (compute:nova)" in r409.json()["detail"]
    assert "dhcp" not in r409.json()["detail"]
    assert admin.delete("/api/reclamation/images/locked", headers=CSRF).status_code == 409
    assert admin.delete("/api/reclamation/images/free", headers=CSRF).status_code == 200
    assert admin.delete("/api/reclamation/server_groups/g", headers=CSRF).status_code == 404
    busy = admin.delete("/api/reclamation/server_groups/busy", headers=CSRF)
    assert busy.status_code == 409 and "2 member(s)" in busy.json()["detail"]
    titles = [e["title"] for e in db.get_recent_events(20)]
    assert "Deleted port: 10.0.0.5" in titles and "Deleted router: r1" in titles
    assert "Delete network failed" in titles and "Delete server group failed" in titles


def test_delete_volume_refuses_glance_store_volumes_unless_image_confirmed_gone(admin, fake_conn):
    db.cache_set("reclamation:candidates", {"unattached_volumes": [
        {"id": "leak", "glance_image_id": "gone1"},
        {"id": "store", "glance_image_id": "live"},
        {"id": "stale"},                       # listed before the image was confirmed gone
    ]})
    assert admin.delete("/api/reclamation/volumes/plain", headers=CSRF).status_code == 200
    assert admin.delete("/api/reclamation/volumes/leak", headers=CSRF).status_code == 200
    for vid in ("store", "stale"):
        res = admin.delete(f"/api/reclamation/volumes/{vid}", headers=CSRF)
        assert res.status_code == 409 and "breaks the image" in res.json()["detail"]
    assert fake_conn == [("delete_volume", "plain"), ("delete_volume", "leak")]


def test_clean_up_deleted_tenants_network_checks_again_then_cleans_in_order(admin, monkeypatch):
    from app.api import reclamation as api
    from app.main import app
    from app.services.openstack import user_connection

    def row(id, resource, verdict="orphaned", deps=(), project=GONE, blocked=None, **kw):
        return {"id": id, "name": id, "project_id": project, "resource": resource,
                "verdict": verdict, "evidence": "x", "blocked": blocked,
                "dependents": list(deps), **kw}

    gw = {"kind": "router_gateway", "id": "old-rt", "port_id": "gwp"}
    rif = {"kind": "router_interface", "id": "old-rt", "port_id": "rifp"}
    vm_gone = {"kind": "vm", "id": "vm-x", "port_id": "vmp"}
    fip_port = {"kind": "floating_ip", "id": "fip9", "port_id": "fp"}
    listed = [row("net", "network", deps=[gw, rif, vm_gone, fip_port]),
              row("fip", "floating_ip"), row("rt", "router", gateway_network_id="ext",
                                             deps=[{"kind": "network", "port_id": "ifp"}]),
              row("busy", "port"), row("stuck", "security_group"),
              row("back", "port", project="p-back"),
              row("shown-in-use", "network", verdict="in_use")]
    db.cache_set("reclamation:candidates", {"deleted_owner_network": listed})
    now = {r["id"]: r for r in listed}
    now["busy"] = {**now["busy"], "verdict": "in_use", "evidence": "VM web exists (ACTIVE)"}
    now["stuck"] = {**now["stuck"],
                    "blocked": "1 orphaned port still have it: clean those up first"}
    loads = []
    monkeypatch.setattr(api, "_live_orphans", lambda conn, gone: loads.append(1) or now)
    monkeypatch.setattr(api.collector, "deleted_projects", lambda conn, ids: ids - {"p-back"})

    calls = []
    class Net:
        def __getattr__(self, name):
            return lambda *a, **kw: calls.append((name, *a, *sorted(kw.items())))
    app.dependency_overrides[user_connection] = lambda: NS(network=Net())
    try:
        res = admin.post("/api/reclamation/deleted_owner/cleanup", headers=CSRF, json={
            "ids": ["net", "rt", "fip", "busy", "stuck", "back", "shown-in-use", "unknown"]})
    finally:
        app.dependency_overrides.pop(user_connection, None)
    body = res.json()
    assert res.status_code == 200 and body["cleaned"] == ["fip", "rt", "net"]
    assert {f["id"]: f["error"] for f in body["failed"]} == {
        "shown-in-use": "Not listed as orphaned at the last collection",
        "unknown": "Not listed as orphaned at the last collection",
        "back": "Keystone has its tenant again",
        "busy": "In use now: VM web exists (ACTIVE)",
        "stuck": "1 orphaned port still have it: clean those up first"}
    assert calls == [
        ("delete_ip", "fip"),
        ("remove_interface_from_router", "rt", ("port_id", "ifp")),
        ("update_router", "rt", ("external_gateway_info", {})),
        ("delete_router", "rt"),
        ("update_router", "old-rt", ("external_gateway_info", {})),
        ("remove_interface_from_router", "old-rt", ("port_id", "rifp")),
        ("delete_port", "vmp", ("ignore_missing", True)),
        ("delete_ip", "fip9", ("ignore_missing", True)),
        ("delete_network", "net"),
    ]
    assert len(loads) == 4   # once, then again when a phase starts after a delete
