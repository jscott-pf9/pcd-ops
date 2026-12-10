"""What could be reclaimed, and what looks wrong (Reclamation & Warnings).

Pure functions over plain records, so every rule is tested on its own. The collector
(agent/collector.py:collect_reclamation) fetches from PCD and the metrics store, turns SDK
objects into records with the *_record functions, and calls these; the resource-reclamation job
(agent/jobs.py) and Right-Sizing use the same rules.

Every candidate carries `id`, `name`, `project_id` and a `reason`. "Since" ages come from
first-seen tracking (db.seen_update): when PCD Ops first saw the item in its category.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime

# PCD's admin project is a hidden background tenant: never shown as a tenant.
HIDDEN_PROJECTS = {"admin"}
# Projects PCD itself uses; hidden from Empty tenants unless asked for.
SYSTEM_PROJECTS = {"service"}

STOPPED = ("SHUTOFF", "ERROR", "SHELVED_OFFLOADED")
# Neutron's own ports: they serve a network, they don't use it.
INFRA_OWNERS = ("network:",)


def _ts(value) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def earliest(*stamps: str | None) -> str | None:
    """The earliest of ISO timestamps, ignoring blanks (they sort as strings once normalised)."""
    vals = [s.replace("Z", "").split("+")[0] for s in stamps if s]
    return min(vals) if vals else None


# ── Records from SDK objects ─────────────────────────────────────────────────────

def server_record(s) -> dict:
    fl = s.flavor or {}
    return {
        "id": s.id, "name": s.name, "status": s.status, "task_state": s.task_state,
        "project_id": s.project_id, "user_id": s.user_id,
        "host": s.compute_host, "hypervisor_hostname": s.hypervisor_hostname,
        "image_id": (s.image or {}).get("id") if isinstance(s.image, dict) else None,
        "vcpus": fl.get("vcpus") or 0, "ram_mb": fl.get("ram") or 0,
        "created_at": _ts(s.created_at), "updated_at": _ts(s.updated_at),
    }


def volume_record(v) -> dict:
    return {
        "id": v.id, "name": v.name or "(unnamed)", "size": v.size or 0, "status": v.status,
        "volume_type": v.volume_type, "availability_zone": v.availability_zone,
        "is_bootable": v.is_bootable, "description": v.description or "",
        "project_id": v.project_id,
        "attachments": [{"server_id": a.get("server_id")} for a in v.attachments or []],
        "image_id": (v.volume_image_metadata or {}).get("image_id"),
        # Glance's Cinder store keeps each image's data in a volume tagged with the image
        "glance_image_id": (v.metadata or {}).get("glance_image_id"),
        "glance_image_owner": (v.metadata or {}).get("image_owner"),
        "created_at": _ts(v.created_at), "updated_at": _ts(v.updated_at),
    }


def port_record(p) -> dict:
    return {
        "id": p.id, "name": p.name or "", "status": p.status,
        "device_owner": p.device_owner or "", "device_id": p.device_id or "",
        "network_id": p.network_id, "project_id": p.project_id,
        "fixed_ips": [f.get("ip_address") for f in p.fixed_ips or []],
        "subnet_ids": [f.get("subnet_id") for f in p.fixed_ips or []],
        "allowed_ips": [a.get("ip_address") for a in p.allowed_address_pairs or []],
        "security_group_ids": list(p.security_group_ids or []),
        "created_at": _ts(p.created_at), "updated_at": _ts(p.updated_at),
    }


def network_record(n) -> dict:
    return {
        "id": n.id, "name": n.name, "project_id": n.project_id, "shared": bool(n.is_shared),
        "external": bool(n.is_router_external), "subnet_ids": n.subnet_ids or [],
        "network_type": n.provider_network_type, "physical_network": n.provider_physical_network,
        "segmentation_id": n.provider_segmentation_id, "created_at": _ts(n.created_at),
    }


def subnet_record(s) -> dict:
    return {"id": s.id, "name": s.name or "", "network_id": s.network_id,
            "project_id": s.project_id, "cidr": s.cidr, "gateway_ip": s.gateway_ip,
            "pools": [f"{a.get('start')}–{a.get('end')}" for a in s.allocation_pools or []],
            "created_at": _ts(s.created_at)}


def router_record(r) -> dict:
    gw = r.external_gateway_info or {}
    return {"id": r.id, "name": r.name, "status": r.status, "project_id": r.project_id,
            "gateway": bool(gw), "gateway_network_id": gw.get("network_id"),
            "created_at": _ts(r.created_at)}


def rbac_record(p) -> dict:
    return {"id": p.id, "object_id": p.object_id, "object_type": p.object_type,
            "action": p.action, "target_project_id": p.target_project_id}


def security_group_record(g) -> dict:
    """With the other groups its rules refer to (remote groups), since a group another group's
    rule refers to is in use."""
    return {"id": g.id, "name": g.name, "project_id": g.project_id,
            "remote_group_ids": sorted({r.get("remote_group_id") for r in
                                        g.security_group_rules or [] if r.get("remote_group_id")}
                                       - {g.id}),
            "created_at": _ts(g.created_at)}


# ── Compute ──────────────────────────────────────────────────────────────────────

def fip_record(f) -> dict:
    return {"id": f.id, "floating_ip_address": f.floating_ip_address,
            "project_id": f.project_id, "port_id": f.port_id, "router_id": f.router_id,
            "floating_network_id": f.floating_network_id,
            "created_at": _ts(f.created_at), "updated_at": _ts(f.updated_at)}


def image_record(i) -> dict:
    """An image without its kind (image or snapshot), which the collector adds."""
    return {"id": i.id, "name": i.name or "(unnamed)", "visibility": i.visibility,
            "status": i.status, "size_gb": round((i.size or 0) / (1024**3), 2),
            "is_protected": bool(i.is_protected), "owner": i.owner,
            "created_at": i.created_at, "updated_at": i.updated_at}


def group_record(g) -> dict:
    return {"id": g.id, "name": g.name, "project_id": g.project_id,
            "policy": g.policy or (g.policies or [None])[0], "members": g.member_ids or []}


def attached_gb(volumes: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in volumes:
        for a in v["attachments"]:
            if a.get("server_id"):
                out[a["server_id"]] = out.get(a["server_id"], 0) + v["size"]
    return out


def stopped_servers(servers: list[dict], volumes: list[dict]) -> list[dict]:
    """SHUTOFF, ERROR or SHELVED_OFFLOADED. Nova's updated_at is when that last changed."""
    gb = attached_gb(volumes)
    return [{
        "id": s["id"], "name": s["name"], "status": s["status"], "project_id": s["project_id"],
        "updated_at": s["updated_at"], "attached_disk_gb": gb.get(s["id"], 0),
        "vcpus": s["vcpus"], "ram_mb": s["ram_mb"], "reason": s["status"].lower(),
        "since_hint": s["updated_at"],
    } for s in servers if s["status"] in STOPPED]


def is_idle(cpu_pct: float | None, net_bps: float | None, iops: float | None,
            cpu_max: float, net_max_bps: float, iops_max: float) -> bool:
    """Idle: CPU, network and disk I/O all under their thresholds. A metric with no data
    doesn't count against it, but CPU must have data."""
    if cpu_pct is None or cpu_pct >= cpu_max:
        return False
    return (net_bps is None or net_bps < net_max_bps) and (iops is None or iops < iops_max)


def idle_servers(servers: list[dict], stats: dict[str, dict], th: dict) -> list[dict]:
    """ACTIVE VMs whose 95th-percentile CPU, network and IOPS over the window (stats, by server
    id) are under the thresholds. VMs younger than the window are left out."""
    out = []
    for s in servers:
        st = stats.get(s["id"])
        if s["status"] != "ACTIVE" or not st:
            continue
        if s["created_at"] and s["created_at"] > th["window_start"]:
            continue
        if is_idle(st.get("cpu_pct"), st.get("net_bps"), st.get("iops"),
                   th["cpu_pct"], th["net_kbps"] * 1024, th["iops"]):
            out.append({
                "id": s["id"], "name": s["name"], "status": s["status"],
                "project_id": s["project_id"], "vcpus": s["vcpus"], "ram_mb": s["ram_mb"],
                "cpu_pct": st.get("cpu_pct"), "net_bps": st.get("net_bps"), "iops": st.get("iops"),
                "reason": "idle",
            })
    return out


def orphaned_vms(servers: list[dict], domains: list[dict] | None, hosts_up: set[str] | None,
                 host_of: dict[str, str], projects: set[str],
                 deleted_users: set[str]) -> list[dict]:
    """VMs that look wrong:
    - unknown: a hypervisor runs a domain Nova has no server for;
    - missing: Nova places a server on a hypervisor that runs no such domain (or another does);
    - owner_deleted: the server's project or user is gone from Keystone.

    `domains` are libvirt_domain_info_meta label sets (domain, hypervisor_id, instance_name,
    project_name, user_uuid); None when there is no libvirt data. `hosts_up` are hypervisor ids
    whose libvirt exporter answered its last scrape; only those are compared. `host_of` maps a
    server's compute service host or hypervisor hostname to the hypervisor id. Servers in the
    middle of something (task_state set) are skipped."""
    out = []
    by_id = {s["id"]: s for s in servers}
    if domains is not None and hosts_up is not None:
        running: dict[str, set[str]] = {}
        for d in domains:
            if d.get("hypervisor_id") in hosts_up:
                running.setdefault(d["domain"], set()).add(d["hypervisor_id"])
        for d in domains:
            if d.get("hypervisor_id") in hosts_up and d["domain"] not in by_id:
                out.append({
                    "id": d["domain"], "name": d.get("instance_name") or d["domain"],
                    "project_id": None, "project_name": d.get("project_name"),
                    "hypervisor_id": d["hypervisor_id"], "hypervisor": d.get("hypervisor"),
                    "kind": "unknown",
                    "reason": "Running on the host, but PCD has no record of this VM",
                })
        for s in servers:
            if s["task_state"]:
                continue
            hyp = host_of.get(s["host"] or "") or host_of.get(s["hypervisor_hostname"] or "")
            if not hyp or hyp not in hosts_up:
                continue
            on = running.get(s["id"], set())
            if hyp in on:
                continue
            reason = ("PCD places it on this host, but it runs on another one" if on
                      else "PCD places it on this host, but the host doesn't run it")
            out.append({
                "id": s["id"], "name": s["name"], "project_id": s["project_id"],
                "status": s["status"], "hypervisor_id": hyp, "kind": "missing", "reason": reason,
            })
    flagged = {o["id"]: o for o in out}
    for s in servers:
        gone = []
        if s["project_id"] and s["project_id"] not in projects:
            gone.append("project")
        if s["user_id"] and s["user_id"] in deleted_users:
            gone.append("user")
        if not gone:
            continue
        reason = f"Its {' and '.join(gone)} no longer exist{'s' if len(gone) == 1 else ''}"
        if s["id"] in flagged:   # one row per VM, with every reason
            flagged[s["id"]]["reason"] += f"; {reason[0].lower()}{reason[1:]}"
            continue
        out.append({
            "id": s["id"], "name": s["name"], "project_id": s["project_id"],
            "status": s["status"], "kind": "owner_deleted", "reason": reason,
        })
    return out


def empty_server_groups(groups: list[dict]) -> list[dict]:
    return [{
        "id": g["id"], "name": g["name"], "policy": g["policy"], "project_id": g["project_id"],
        "reason": "no members",
    } for g in groups if not g["members"]]


# ── Storage ──────────────────────────────────────────────────────────────────────

def unattached_volumes(volumes: list[dict], gone_images: set[str] | None = None) -> list[dict]:
    """Available volumes with no attachment. Cinder's updated_at changes on detach, so it's a
    floor for how long the volume has been unattached.

    Volumes Glance's Cinder store keeps image data in (`image-<image id>`) back the image:
    deleting one breaks it. One is listed only when its image is in `gone_images`, the images
    Glance confirmed deleted (`store_images_to_check`); an image missing from the image list
    proves nothing, since Glance doesn't list other tenants' private images to everyone."""
    out = []
    for v in volumes:
        if v["status"] != "available" or v["attachments"]:
            continue
        reason, kind, extra = "unattached", "volume", {}
        if v.get("glance_image_id"):
            if v["glance_image_id"] not in (gone_images or set()):
                continue
            reason, kind = "Glance image store volume; its image was deleted", "image_store"
            extra = {"glance_image_id": v["glance_image_id"]}
        out.append({
            **{k: v[k] for k in ("id", "name", "size", "volume_type", "availability_zone",
                                 "is_bootable", "description", "project_id", "created_at",
                                 "updated_at")},
            "reason": reason, "kind": kind, "since_hint": v["updated_at"], **extra,
        })
    return out


def sees_all_images(images: list[dict], own_project: str | None) -> bool:
    """Whether Glance lists other tenants' private images to PCD Ops, i.e. treats it as an
    admin. PCD's Glance may not, even with the admin role: it then lists public, shared and
    community images and the install project's own. Without such an image in the list there's
    no telling, so this answers no."""
    return bool(own_project) and any(
        i["visibility"] == "private" and i.get("owner") not in (None, own_project)
        for i in images)


def store_images_to_check(volumes: list[dict], listed: set[str], own_project: str | None,
                          sees_all: bool) -> set[str]:
    """Images of unattached Glance store volumes that aren't in the image list but that
    Glance would show PCD Ops if they existed: only these can be proven deleted, by a 404 for
    the image itself. Another tenant's image (the volume's `image_owner`) can only be checked
    when Glance shows PCD Ops every tenant's images."""
    return {
        v["glance_image_id"] for v in volumes
        if v.get("glance_image_id") and v["glance_image_id"] not in listed
        and v["status"] == "available" and not v["attachments"]
        and (sees_all or (own_project and v.get("glance_image_owner") == own_project))
    }


def image_use(servers: list[dict], volumes: list[dict],
              domains: list[dict] | None = None) -> dict[str, dict[str, int]]:
    """{image id: {"vms": n, "volumes": n}}. A VM uses an image if Nova says it booted from it
    or its libvirt domain's root disk is the image; a volume uses it if made from it."""
    use: dict[str, dict[str, int]] = {}
    vm_images = {s["id"]: s["image_id"] for s in servers if s["image_id"]}
    for d in domains or []:
        if d.get("root_type") == "image" and d.get("root_uuid"):
            vm_images.setdefault(d["domain"], d["root_uuid"])
    for iid in vm_images.values():
        use.setdefault(iid, {"vms": 0, "volumes": 0})["vms"] += 1
    for v in volumes:
        if v["image_id"]:
            use.setdefault(v["image_id"], {"vms": 0, "volumes": 0})["volumes"] += 1
    return use


def unused_images(images: list[dict], use: dict[str, dict[str, int]]) -> list[dict]:
    """Images and snapshots no VM and no volume uses."""
    return [{
        **{k: i.get(k) for k in ("id", "name", "visibility", "status", "size_gb", "is_protected",
                                 "kind", "snapshot_type", "created_at", "updated_at")},
        "project_id": i.get("owner"), "reason": "not used by any VM or volume",
    } for i in images if i["id"] not in use]


# ── Network ──────────────────────────────────────────────────────────────────────

def unused_floating_ips(fips: list[dict]) -> list[dict]:
    return [{
        "id": f["id"], "floating_ip_address": f["floating_ip_address"],
        "project_id": f["project_id"], "name": f["floating_ip_address"],
        "reason": "not associated", "since_hint": f.get("updated_at"),
    } for f in fips if not f.get("port_id")]


def is_consumer(port: dict) -> bool:
    """A port something uses the network through: a VM, a load balancer, a bare-metal node.
    Neutron's own ports (DHCP, metadata, router, floating IP) and unbound ports aren't."""
    owner = port["device_owner"]
    return bool(owner) and not owner.startswith(INFRA_OWNERS)


def orphaned_ports(ports: list[dict], server_ids: set[str], router_ids: set[str]) -> list[dict]:
    """Ports left behind:
    - unbound: no owner and no device (unless its IP is another port's allowed address: a VIP);
    - vm_gone: a compute:* port whose VM no longer exists;
    - router_gone: a router interface whose router no longer exists."""
    vips = {ip for p in ports for ip in p["allowed_ips"] if ip}
    out = []
    for p in ports:
        owner, dev = p["device_owner"], p["device_id"]
        if not owner and not dev:
            if any(ip in vips for ip in p["fixed_ips"]):
                continue
            kind, reason = "unbound", "not attached to anything"
        elif owner.startswith("compute:") and dev and dev not in server_ids:
            kind, reason = "vm_gone", "its VM no longer exists"
        elif owner == "network:router_interface" and dev and dev not in router_ids:
            kind, reason = "router_gone", "its router no longer exists"
        else:
            continue
        out.append({
            "id": p["id"], "name": p["name"] or p["id"][:8], "status": p["status"],
            "network_id": p["network_id"], "fixed_ips": p["fixed_ips"], "device_owner": owner,
            "device_id": dev, "project_id": p["project_id"], "created_at": p["created_at"],
            "kind": kind, "reason": reason, "since_hint": p["updated_at"],
        })
    return out


def network_consumers(ports: list[dict]) -> Counter:
    return Counter(p["network_id"] for p in ports if is_consumer(p))


def unused_routers(routers: list[dict], ports: list[dict], fips: list[dict]) -> list[dict]:
    """Routers nothing goes through: no interfaces, or interfaces only on networks with no VMs,
    and no floating IPs using them."""
    consumers = network_consumers(ports)
    fip_routers = Counter(f.get("router_id") for f in fips if f.get("router_id"))
    out = []
    for r in routers:
        ifaces = [p for p in ports if p["device_id"] == r["id"]
                  and p["device_owner"].startswith("network:router_interface")]
        if fip_routers[r["id"]]:
            continue
        if any(consumers[p["network_id"]] for p in ifaces):
            continue
        out.append({
            "id": r["id"], "name": r["name"] or r["id"][:8], "status": r["status"],
            "project_id": r["project_id"], "gateway": r["gateway"],
            "interfaces": [{"port_id": p["id"], "network_id": p["network_id"],
                            "subnet_ids": p["subnet_ids"], "fixed_ips": p["fixed_ips"]}
                           for p in ifaces],
            "reason": "no interfaces" if not ifaces else "its networks have no VMs",
        })
    return out


def unused_networks(networks: list[dict], ports: list[dict]) -> list[dict]:
    """Tenant networks (not external) with no VM or other consumer on them."""
    consumers = network_consumers(ports)
    routers_on: dict[str, list[str]] = {}
    for p in ports:
        if p["device_owner"].startswith("network:router_interface"):
            routers_on.setdefault(p["network_id"], []).append(p["device_id"])
    return [{
        "id": n["id"], "name": n["name"] or n["id"][:8], "project_id": n["project_id"],
        "shared": n["shared"], "subnets": len(n["subnet_ids"]),
        "routers": routers_on.get(n["id"], []), "created_at": n["created_at"],
        "reason": "no VMs",
    } for n in networks if not n["external"] and not consumers[n["id"]]]


# ── Network objects of deleted tenants ───────────────────────────────────────────
#
# Neutron keeps a network, router or port when Keystone deletes its project. PCD's UI lists
# network objects by tenant, so these disappear from it while they may keep working: an
# external network a live router uses as its gateway vanishes from the network list, and the
# router shows that gateway as "undefined". Each object gets a verdict, in use or orphaned,
# with the evidence; only orphaned ones can be cleaned up (api/reclamation.py checks again
# against PCD first, with these same rules).
#
# What makes something in use:
# - a VM port: its VM still exists in Nova (running or stopped); orphaned once the VM is gone;
# - a router port: its router is a live tenant's, or a deleted tenant's router something routes
#   through (floating IPs on in-use ports, or VMs on the networks behind it);
# - a floating IP port: the floating IP is associated with an in-use port;
# - an unbound port: its address is another port's allowed address (a VIP);
# - any other port (load balancer, bare metal…): ACTIVE, or owned by a live tenant;
# - a network or subnet: open to other tenants (external, shared, RBAC), or any in-use port;
# - a security group: an in-use port has it, or a live tenant's group has a rule naming it.

# Neutron's own ports on a network: they serve it, nothing depends on it through them.
NETWORK_SERVICE_PORTS = ("network:dhcp", "network:distributed")
# RBAC actions that open a network to other tenants.
OPENING_RBAC = ("access_as_external", "access_as_shared")
DEPENDENT_NOUN = {"vm": "port", "port": "port", "floating_ip": "floating IP"}
RESOURCE_LABEL = {"network": "network", "subnet": "subnet", "router": "router", "port": "port",
                  "security_group": "security group", "floating_ip": "floating IP"}
# Cleanup order: what is attached to something goes before it.
CLEANUP_ORDER = ("floating_ip", "port", "router", "subnet", "network", "security_group")

REMEDY = {
    ("network", "in_use"): (
        "Neutron can't change a network's owner. Leave it: it works, it's only missing from "
        "PCD's UI. Or, in a planned window: clear the gateway of the routers listed and detach "
        "their interfaces, delete the network, recreate it under a live tenant with the same "
        "type, segment, subnets, pools and RBAC, then attach them again."),
    ("network", "orphaned"): (
        "Clean up deletes it with its subnets: its DHCP and metadata ports go with it, the "
        "orphaned ports listed are deleted and deleted tenants' idle routers are detached."),
    ("subnet", "in_use"): (
        "A subnet can't change owner, and recreating it means readdressing the ports in it. "
        "Leave it unless its network is rebuilt anyway."),
    ("subnet", "orphaned"): "Clean up deletes it and the orphaned ports in it.",
    ("router", "in_use"): (
        "A router can't change owner. Leave it, or in a planned window recreate it under a live "
        "tenant and move its interfaces, gateway and floating IPs to the new one."),
    ("router", "orphaned"): "Clean up detaches its interfaces, clears its gateway and deletes it.",
    ("port", "in_use"): (
        "Still in use: find out who owns the device before deleting it. A VM of a deleted "
        "tenant is also listed under Orphaned VMs."),
    ("port", "orphaned"): "Clean up deletes it, freeing its addresses.",
    ("security_group", "in_use"): (
        "Still used: give its ports a live tenant's security group, and change the rules that "
        "name it, then clean it up."),
    ("security_group", "orphaned"): "Clean up deletes it.",
    ("floating_ip", "in_use"): (
        "Still associated: move the address to a live tenant before releasing it."),
    ("floating_ip", "orphaned"): "Clean up releases it to the pool.",
}


def deleted_owner_network(gone: set[str], networks: list[dict], subnets: list[dict],
                          routers: list[dict], ports: list[dict], security_groups: list[dict],
                          fips: list[dict], rbac: list[dict],
                          servers: list[dict]) -> list[dict]:
    """Networks, subnets, routers, ports, security groups and floating IPs whose project is in
    `gone` (projects Keystone confirmed deleted). Each has a `verdict` (in_use or orphaned),
    `evidence` saying why, the objects that depend on it with their owners and their own
    verdicts, and `blocked` when it is orphaned but can't be cleaned up yet. An object listed
    under another is not listed again: a deleted tenant's network carries its subnets and
    ports, its router carries its interfaces.

    Each dependent is {kind, id, name, project_id, port_id, ips, status, in_use, evidence}; kind
    router_gateway, router_interface, vm, floating_ip or port for a port, network for a
    router's interface, security_group for a group whose rule names this one."""
    def dead(pid) -> bool:
        return bool(pid) and pid in gone

    router_by = {r["id"]: r for r in routers}
    server_by = {s["id"]: s for s in servers}
    net_by = {n["id"]: n for n in networks}
    port_by = {p["id"]: p for p in ports}
    fip_by = {f["id"]: f for f in fips}
    vips = {ip for p in ports for ip in p["allowed_ips"] if ip}
    net_name = lambda nid: (net_by.get(nid) or {}).get("name") or (nid or "")[:8]  # noqa: E731

    def port_use(p: dict) -> tuple[bool, str]:
        """Whether a port that isn't a router's is in use, and why."""
        owner, dev = p["device_owner"], p["device_id"]
        if owner.startswith("compute:"):
            s = server_by.get(dev)
            return ((True, f"VM {s['name']} exists ({s['status']})") if s
                    else (False, "its VM is gone"))
        if owner == "network:floatingip":
            f = fip_by.get(dev)
            q = port_by.get((f or {}).get("port_id") or "")
            if not f or not f.get("port_id"):
                return False, "floating IP not associated"
            if q and not port_use(q)[0]:
                return False, "floating IP's port is orphaned"
            return True, f"floating IP {f['floating_ip_address']} is associated"
        if not owner and not dev:
            if any(ip in vips for ip in p["fixed_ips"]):
                return True, "its address is another port's VIP"
            return False, "not attached to anything"
        if p["status"] == "ACTIVE":
            return True, f"{owner or 'port'} is ACTIVE"
        if p["project_id"] and not dead(p["project_id"]):
            return True, f"{owner or 'port'} of a live tenant"
        return False, f"{owner or 'port'} is {p['status']}"

    consumers: Counter = Counter(p["network_id"] for p in ports
                                 if is_consumer(p) and port_use(p)[0])

    def live_consumers(nid: str) -> int:
        """VMs and other consumers on a network that are in use."""
        return consumers[nid]

    def router_use(r: dict) -> tuple[bool, str]:
        if not dead(r["project_id"]):
            return True, "a live tenant's router"
        for f in fips:
            if f.get("router_id") == r["id"] and f.get("port_id"):
                q = port_by.get(f["port_id"])
                if not q or port_use(q)[0]:
                    return True, f"floating IP {f['floating_ip_address']} goes through it"
        busy = sorted({net_name(p["network_id"]) for p in ports if p["device_id"] == r["id"]
                       and p["device_owner"].startswith("network:router_interface")
                       and live_consumers(p["network_id"])})
        if busy:
            return True, f"VMs on {', '.join(busy)} route through it"
        return False, "nothing routes through it"

    def through(p: dict) -> dict:
        """What uses a port, who owns that, and whether it is in use."""
        owner, dev = p["device_owner"], p["device_id"]
        if owner.startswith("network:router_") and dev in router_by:
            kind = "router_gateway" if owner == "network:router_gateway" else "router_interface"
            r = router_by[dev]
            use, why = router_use(r)
            d = {"kind": kind, "id": r["id"], "name": r["name"] or r["id"][:8],
                 "project_id": r["project_id"]}
        elif owner.startswith("network:router_"):
            use, why = False, "its router is gone"
            d = {"kind": "port", "id": p["id"], "name": f"{owner} (router gone)",
                 "project_id": p["project_id"]}
        else:
            use, why = port_use(p)
            if owner.startswith("compute:"):
                s = server_by.get(dev)
                d = {"kind": "vm", "id": dev, "name": s["name"] if s else dev[:8],
                     "project_id": s["project_id"] if s else p["project_id"]}
            elif owner == "network:floatingip":
                d = {"kind": "floating_ip", "id": dev, "name": ", ".join(p["fixed_ips"]),
                     "project_id": (fip_by.get(dev) or {}).get("project_id") or p["project_id"]}
            else:
                d = {"kind": "port", "id": p["id"], "name": p["name"] or owner or p["id"][:8],
                     "project_id": p["project_id"]}
        return {**d, "port_id": p["id"], "ips": p["fixed_ips"], "status": p["status"],
                "device_owner": owner, "in_use": use, "evidence": why}

    def blocker(resource: str, deps: list[dict]) -> str | None:
        """Why an orphaned object can't be cleaned up yet: cleanup never removes what a live
        tenant owns, and Neutron won't delete a router with floating IPs through it."""
        if resource == "router":
            f = next((d for d in deps if d["kind"] == "floating_ip"), None)
            return f and f"floating IP {f['name']} is associated through it: release it first"
        if resource in ("network", "subnet"):
            live = next((d for d in deps if d["kind"] in ("vm", "port", "floating_ip")
                         and d["project_id"] and not dead(d["project_id"])), None)
            return live and (f"a live tenant's {DEPENDENT_NOUN[live['kind']]} "
                             f"{live['name']} is on it: clean that up first")
        return None

    def item(resource: str, obj: dict, name: str, deps: list[dict],
             reason: str, opened: str = "", **extra) -> dict:
        used = [d["evidence"] for d in deps if d["in_use"]]
        verdict = "in_use" if opened or used else "orphaned"
        evidence = "; ".join(([opened] if opened else []) + used) or (
            "nothing uses it" if not deps else
            "; ".join(sorted({d["evidence"] for d in deps})))
        return {
            "id": obj["id"], "name": name, "project_id": obj["project_id"], "resource": resource,
            "kind": resource, "verdict": verdict, "evidence": evidence,
            "blocked": blocker(resource, deps) if verdict == "orphaned" else None,
            "reason": reason, "dependents": deps, "remediation": REMEDY[(resource, verdict)],
            "created_at": obj.get("created_at"), **extra,
        }

    out: list[dict] = []
    covered: set[str] = set()      # ports already shown under their network or router

    for n in networks:
        if not dead(n["project_id"]):
            continue
        on = [p for p in ports if p["network_id"] == n["id"]]
        covered.update(p["id"] for p in on)
        deps = [through(p) for p in on if p["device_owner"] not in NETWORK_SERVICE_PORTS]
        rules = [{"action": x["action"], "target_project_id": x["target_project_id"]}
                 for x in rbac if x["object_id"] == n["id"] and x["object_type"] == "network"]
        opened = ("external network" if n["external"] else "shared network" if n["shared"]
                  else next((f"RBAC {x['action']}" for x in rules
                             if x["action"] in OPENING_RBAC), ""))
        routed = [d for d in deps if d["kind"].startswith("router_") and d["in_use"]]
        reason = "Its tenant was deleted, so PCD's UI no longer lists this network"
        if routed:
            names = ", ".join(sorted({d["name"] for d in routed}))
            reason += f"; router {names} shows its interface on it as \"undefined\""
        out.append(item(
            "network", n, n["name"] or n["id"][:8], deps, reason, opened,
            network_type=n.get("network_type"), physical_network=n.get("physical_network"),
            segmentation_id=n.get("segmentation_id"), external=n["external"],
            shared=n["shared"], rbac=rules,
            subnets=[{k: s[k] for k in ("id", "name", "cidr", "gateway_ip", "pools")}
                     for s in subnets if s["network_id"] == n["id"]]))
    gone_nets = {n["id"] for n in networks if dead(n["project_id"])}

    for s in subnets:
        if not dead(s["project_id"]) or s["network_id"] in gone_nets:
            continue
        deps = [through(p) for p in ports if s["id"] in p["subnet_ids"]
                and p["device_owner"] not in NETWORK_SERVICE_PORTS]
        out.append(item(
            "subnet", s, s["name"] or s["cidr"] or s["id"][:8], deps,
            "Its tenant was deleted; its network belongs to a live tenant",
            cidr=s["cidr"], network_id=s["network_id"], network_name=net_name(s["network_id"])))

    for r in routers:
        if not dead(r["project_id"]):
            continue
        mine = [p for p in ports if p["device_id"] == r["id"]]
        covered.update(p["id"] for p in mine)
        deps = []
        for p in mine:
            if not p["device_owner"].startswith("network:router_interface"):
                continue
            vms = live_consumers(p["network_id"])
            deps.append({"kind": "network", "id": p["network_id"],
                         "name": net_name(p["network_id"]),
                         "project_id": (net_by.get(p["network_id"]) or {}).get("project_id"),
                         "port_id": p["id"], "ips": p["fixed_ips"], "status": p["status"],
                         "vms": vms, "in_use": vms > 0,
                         "evidence": f"VMs on {net_name(p['network_id'])} route through it"
                         if vms else f"no VMs on {net_name(p['network_id'])}"})
        for f in fips:
            if f.get("router_id") == r["id"]:
                q = port_by.get(f.get("port_id") or "")
                use = bool(f.get("port_id")) and (not q or port_use(q)[0])
                deps.append({"kind": "floating_ip", "id": f["id"],
                             "name": f["floating_ip_address"], "project_id": f["project_id"],
                             "ips": [f["floating_ip_address"]], "status": None, "in_use": use,
                             "evidence": f"floating IP {f['floating_ip_address']} "
                             + ("goes through it" if use else "is not in use")})
        out.append(item(
            "router", r, r["name"] or r["id"][:8], deps,
            "Its tenant was deleted, so PCD's UI no longer lists this router",
            gateway_network_id=r.get("gateway_network_id"),
            gateway_network_name=net_name(r.get("gateway_network_id"))
            if r.get("gateway_network_id") else None))

    for p in ports:
        if not dead(p["project_id"]) or p["id"] in covered:
            continue
        if p["device_owner"] in NETWORK_SERVICE_PORTS:
            continue
        out.append(item(
            "port", p, p["name"] or (p["fixed_ips"] or [p["id"][:8]])[0], [through(p)],
            "Its tenant was deleted; it is on a live tenant's network",
            network_id=p["network_id"], network_name=net_name(p["network_id"]),
            ips=p["fixed_ips"]))

    for g in security_groups:
        if not dead(g["project_id"]):
            continue
        deps = [through(p) for p in ports if g["id"] in p.get("security_group_ids", ())]
        for o in security_groups:
            if o["id"] != g["id"] and g["id"] in o.get("remote_group_ids", ()):
                live = not dead(o["project_id"])
                deps.append({"kind": "security_group", "id": o["id"], "name": o["name"],
                             "project_id": o["project_id"], "ips": [], "status": None,
                             "in_use": live, "evidence": f"a rule of group {o['name']} names it"})
        it = item("security_group", g, g["name"] or g["id"][:8], deps,
                  "Its tenant was deleted, so PCD's UI no longer lists this security group")
        stuck = [d for d in deps if d["kind"] != "security_group"]
        if it["verdict"] == "orphaned" and stuck:
            it["blocked"] = (f"{len(stuck)} orphaned port{'s' if len(stuck) > 1 else ''} still "
                             "have it: clean those up first")
        out.append(it)

    for f in fips:
        if not dead(f["project_id"]):
            continue
        q = port_by.get(f.get("port_id") or "")
        if q:
            deps = [through(q)]
        elif f.get("port_id"):
            deps = [{"kind": "port", "id": f["port_id"], "name": f["port_id"][:8],
                     "project_id": None, "ips": [], "status": None, "in_use": True,
                     "evidence": "associated with a port PCD Ops can't see"}]
        else:
            deps = []
        out.append(item(
            "floating_ip", f, f["floating_ip_address"], deps,
            "Its tenant was deleted, so PCD's UI no longer lists this floating IP",
            floating_ip_address=f["floating_ip_address"]))

    out.sort(key=lambda i: (i["verdict"] != "in_use", CLEANUP_ORDER.index(i["resource"]),
                            i["name"] or ""))
    return out


# ── Tenants ──────────────────────────────────────────────────────────────────────

def empty_tenants(projects: list[dict], owned: Counter, role_counts: Counter) -> list[dict]:
    """Projects that own nothing. `owned` counts each project's servers, volumes, snapshots,
    networks, ports, routers, floating IPs, images and non-default security groups. The admin
    project is never listed; system projects are marked so the page can hide them."""
    return [{
        "id": p["id"], "name": p["name"], "project_id": p["id"], "enabled": p["enabled"],
        "description": p.get("description") or "", "domain_id": p.get("domain_id"),
        "system": p["name"] in SYSTEM_PROJECTS or bool(p.get("is_domain")),
        "role_assignments": role_counts[p["id"]], "reason": "owns nothing",
    } for p in projects if p["name"] not in HIDDEN_PROJECTS and not owned[p["id"]]]


def deleted_tenants(gone: set[str], owned: dict[str, Counter]) -> list[dict]:
    """Projects Keystone deleted while they still owned something. `owned` maps a resource
    kind (servers, volumes, networks…) to how many each project owns."""
    out = []
    for pid in sorted(gone):
        counts = {kind: c[pid] for kind, c in owned.items() if c[pid]}
        if not counts:
            continue
        what = ", ".join(f"{n} {k.replace('_', ' ')[:-1] if n == 1 else k.replace('_', ' ')}"
                         for k, n in counts.items())
        out.append({"id": pid, "name": f"Deleted tenant {pid[:8]}", "project_id": pid,
                    "kind": "deleted", "owns": counts, "total": sum(counts.values()),
                    "reason": f"Deleted from Keystone; still owns {what}"})
    return out


# What deleting a candidate frees, for the page's totals.
CATEGORIES = (
    "stopped_servers", "idle_servers", "orphaned_vms", "empty_server_groups",
    "unattached_volumes", "unused_images",
    "unused_floating_ips", "orphaned_ports", "unused_routers", "unused_networks",
    "deleted_owner_network", "empty_tenants", "deleted_tenants",
)
