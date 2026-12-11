import asyncio
from collections.abc import Callable

import openstack.connection
from fastapi import APIRouter, Depends, HTTPException
from openstack import exceptions as os_exc
from pydantic import BaseModel

from app.agent import collector
from app.services import db, reclamation
from app.services.db import cache_get
from app.services.openstack import user_connection

router = APIRouter(prefix="/reclamation", tags=["reclamation"])


@router.get("/candidates")
async def reclamation_candidates():
    """Everything Reclamation & Warnings lists, by category (services/reclamation.py), with
    `notes` saying why a category couldn't be checked, `idle_rule` and `orphan_check`."""
    data, _ = cache_get("reclamation:candidates")
    if data is None:
        raise HTTPException(503, detail={"code": "no_data", "key": "reclamation:candidates"})
    return data


_STATUS = ((os_exc.ResourceNotFound, 404), (os_exc.ConflictException, 409),
           (os_exc.ForbiddenException, 403), (os_exc.BadRequestException, 400))


# ── Mutations stay live (no caching), with the signed-in user's token ─────────────

async def _reclaim(event: str, what: str, item_id: str,
                   act: Callable[[], str | None], result: dict) -> dict:
    """Run `act` (returns the item's display name), log the outcome ("Delete port failed",
    "Deleted port: x"), and turn PCD's refusal into the same status code with its message."""
    verb, noun = what.split(" ", 1)
    done = f"{verb}d {noun}"
    try:
        name = await asyncio.to_thread(act) or item_id[:8]
    except HTTPException as e:
        db.event_log(event, f"{what} failed", level="error", detail=str(e.detail),
                     component="Reclamation")
        raise
    except os_exc.SDKException as e:
        code = getattr(e, "status_code", None) or next(
            (c for t, c in _STATUS if isinstance(e, t)), None)
        status = code if isinstance(code, int) and 400 <= code < 500 else 502
        detail = getattr(e, "details", None) or str(e)
        db.event_log(event, f"{what} failed", level="error", detail=detail, component="Reclamation")
        raise HTTPException(status, detail=detail) from None
    db.event_log(event, f"{done}: {name}", level="success", component="Reclamation")
    return result


@router.delete("/servers/{server_id}")
async def delete_server(server_id: str,
                        conn: openstack.connection.Connection = Depends(user_connection)):
    """Force-delete a server (irreversible)."""
    def act():
        name = conn.compute.get_server(server_id).name
        conn.compute.delete_server(server_id, force=True)
        return name
    return await _reclaim("server_delete", "Delete server", server_id, act, {"deleted": server_id})


def _store_image_gone(conn, volume_id: str, image_id: str) -> bool:
    """Whether the last collection confirmed `image_id` deleted (only it can tell whether
    Glance would show PCD Ops that image) and Glance still answers 404 for it."""
    data, _ = cache_get("reclamation:candidates")
    if not any(i["id"] == volume_id and i.get("glance_image_id") == image_id
               for i in (data or {}).get("unattached_volumes") or []):
        return False
    try:
        conn.image.get_image(image_id)
    except os_exc.ResourceNotFound:
        return True
    except os_exc.SDKException:
        pass
    return False


@router.delete("/volumes/{volume_id}")
async def delete_volume(volume_id: str,
                        conn: openstack.connection.Connection = Depends(user_connection)):
    """Delete a Cinder volume (irreversible). A volume Glance's Cinder store keeps an image's
    data in is deleted only when Reclamation listed it as left behind by a deleted image and
    Glance still says that image is gone: deleting it otherwise breaks the image."""
    def act():
        v = conn.block_storage.get_volume(volume_id)
        image_id = (v.metadata or {}).get("glance_image_id")
        if image_id and not _store_image_gone(conn, volume_id, image_id):
            raise HTTPException(409, detail=(
                f"Glance keeps the data of image {image_id} in this volume: deleting it breaks "
                "the image. Delete the image instead."))
        conn.block_storage.delete_volume(volume_id)
        return v.name
    return await _reclaim("volume_delete", "Delete volume", volume_id, act, {"deleted": volume_id})


@router.delete("/floating_ips/{fip_id}")
async def release_floating_ip(fip_id: str,
                              conn: openstack.connection.Connection = Depends(user_connection)):
    """Release an unused floating IP back to the pool (irreversible)."""
    def act():
        addr = conn.network.get_ip(fip_id).floating_ip_address
        conn.network.delete_ip(fip_id)
        return addr
    return await _reclaim("fip_release", "Release floating IP", fip_id, act, {"released": fip_id})


@router.delete("/ports/{port_id}")
async def delete_port(port_id: str,
                      conn: openstack.connection.Connection = Depends(user_connection)):
    """Delete an orphaned port, freeing its IP addresses (irreversible)."""
    def act():
        port = conn.network.get_port(port_id)
        conn.network.delete_port(port_id)
        return port.name or ", ".join(f["ip_address"] for f in port.fixed_ips or [])
    return await _reclaim("port_delete", "Delete port", port_id, act, {"deleted": port_id})


@router.delete("/routers/{router_id}")
async def delete_router(router_id: str,
                        conn: openstack.connection.Connection = Depends(user_connection)):
    """Delete a router: detach its interfaces, clear its gateway, then delete it (irreversible)."""
    def act():
        r = conn.network.get_router(router_id)
        for p in conn.network.ports(device_id=router_id):
            if (p.device_owner or "").startswith("network:router_interface"):
                conn.network.remove_interface_from_router(r, port_id=p.id)
        if r.external_gateway_info:
            conn.network.update_router(r, external_gateway_info={})
        conn.network.delete_router(r)
        return r.name
    return await _reclaim("router_delete", "Delete router", router_id, act, {"deleted": router_id})


@router.delete("/networks/{network_id}")
async def delete_network(network_id: str,
                         conn: openstack.connection.Connection = Depends(user_connection)):
    """Delete a network with its subnets; Neutron removes its DHCP and metadata ports. 409 names
    the ports still using it (irreversible)."""
    def act():
        net = conn.network.get_network(network_id)
        try:
            conn.network.delete_network(network_id)
        except os_exc.ConflictException:
            infra = ("network:dhcp", "network:distributed")
            users = [p for p in conn.network.ports(network_id=network_id)
                     if not (p.device_owner or "").startswith(infra)]
            names = ", ".join(f"{p.name or p.id[:8]} ({p.device_owner or 'unbound'})"
                              for p in users)
            raise HTTPException(409, detail=f"Network {net.name or network_id[:8]} is still in use"
                                            + (f" by: {names}" if names else "")) from None
        return net.name
    return await _reclaim("network_delete", "Delete network", network_id, act,
                          {"deleted": network_id})


@router.delete("/server_groups/{group_id}")
async def delete_server_group(group_id: str,
                              conn: openstack.connection.Connection = Depends(user_connection)):
    """Delete a server group (irreversible). Refused while it has members."""
    def act():
        group = conn.compute.get_server_group(group_id)
        if group.member_ids:
            raise HTTPException(409, detail=(
                f"Server group {group.name or group_id[:8]} still has "
                f"{len(group.member_ids)} member(s)"))
        conn.compute.delete_server_group(group_id)
        return group.name
    return await _reclaim("server_group_delete", "Delete server group", group_id, act,
                          {"deleted": group_id})


@router.delete("/images/{image_id}")
async def delete_image(image_id: str,
                       conn: openstack.connection.Connection = Depends(user_connection)):
    """Delete a Glance image or snapshot; 409 if it's protected (irreversible). Deleting a
    volume-backed VM's snapshot image leaves its Cinder snapshots."""
    def act():
        img = conn.image.get_image(image_id)
        if img.is_protected:
            raise HTTPException(409, detail=f"Image {img.name} is protected; "
                                            "unprotect it in PCD first.")
        conn.image.delete_image(image_id)
        return img.name
    return await _reclaim("image_delete", "Delete image", image_id, act, {"deleted": image_id})


# ── Network resources of deleted tenants ──────────────────────────────────────────

class CleanupRequest(BaseModel):
    ids: list[str]


def _live_orphans(conn, gone: set[str]) -> dict[str, dict]:
    """The deleted tenants' network objects as PCD has them now, by the collector's rules."""
    n = conn.network
    return {i["id"]: i for i in reclamation.deleted_owner_network(
        gone,
        [reclamation.network_record(x) for x in n.networks()],
        [reclamation.subnet_record(x) for x in n.subnets()],
        [reclamation.router_record(x) for x in n.routers()],
        [reclamation.port_record(x) for x in n.ports()],
        [reclamation.security_group_record(x) for x in n.security_groups()],
        [reclamation.fip_record(x) for x in n.ips()],
        [reclamation.rbac_record(x) for x in n.rbac_policies()],
        [reclamation.server_record(x) for x in conn.compute.servers(all_projects=True)])}


def _clear(conn, d: dict, subnet_id: str | None = None) -> None:
    """Take an orphaned dependent off a network or subnet: detach a router (its interface on
    the subnet, or its gateway), release a floating IP, or delete a port."""
    n = conn.network
    if d["kind"] == "router_interface":
        if subnet_id:
            n.remove_interface_from_router(d["id"], subnet_id=subnet_id)
        else:
            n.remove_interface_from_router(d["id"], port_id=d["port_id"])
    elif d["kind"] == "router_gateway":
        n.update_router(d["id"], external_gateway_info={})
    elif d["kind"] == "floating_ip":
        n.delete_ip(d["id"], ignore_missing=True)
    else:
        n.delete_port(d["port_id"], ignore_missing=True)


def _clean(conn, it: dict) -> None:
    n = conn.network
    match it["resource"]:
        case "floating_ip":
            n.delete_ip(it["id"])
        case "port":
            d = it["dependents"][0] if it["dependents"] else None
            if d and d["kind"] == "floating_ip":   # Neutron deletes these with their IP only
                n.delete_ip(d["id"], ignore_missing=True)
            else:
                n.delete_port(it["id"])
        case "router":
            for d in it["dependents"]:
                if d["kind"] == "network":
                    n.remove_interface_from_router(it["id"], port_id=d["port_id"])
            if it.get("gateway_network_id"):
                n.update_router(it["id"], external_gateway_info={})
            n.delete_router(it["id"])
        case "subnet":
            for d in it["dependents"]:
                _clear(conn, d, subnet_id=it["id"])
            n.delete_subnet(it["id"])
        case "network":
            for d in it["dependents"]:
                _clear(conn, d)
            n.delete_network(it["id"])
        case "security_group":
            n.delete_security_group(it["id"])


def _clean_up(conn, ids: list[str]) -> dict:
    data, _ = cache_get("reclamation:candidates")
    listed = {i["id"]: i for i in (data or {}).get("deleted_owner_network") or []}
    out: dict = {"cleaned": [], "failed": []}

    def failed(i: str, name: str, why: str) -> None:
        out["failed"].append({"id": i, "name": name, "error": why})
        db.event_log("deleted_owner_cleanup", f"Clean up {name} failed", level="error",
                     detail=why, component="Reclamation")

    wanted = []
    for i in dict.fromkeys(ids):
        it = listed.get(i)
        if not it or it["verdict"] != "orphaned":
            failed(i, (it or {}).get("name") or i[:8],
                   "Not listed as orphaned at the last collection")
        else:
            wanted.append(it)
    if not wanted:
        return out
    gone = collector.deleted_projects(conn, {it["project_id"] for it in wanted})
    wanted.sort(key=lambda it: reclamation.CLEANUP_ORDER.index(it["resource"]))
    live, phase, dirty = None, None, False
    for it in wanted:
        label = reclamation.RESOURCE_LABEL[it["resource"]]
        name = f"{label} {it['name']}"
        if it["project_id"] not in gone:
            failed(it["id"], name, "Keystone has its tenant again")
            continue
        # PCD as it is now; again when a phase starts after deletes (a port cleaned up can
        # unblock a security group)
        if live is None or (dirty and it["resource"] != phase):
            live, dirty = _live_orphans(conn, gone), False
        phase = it["resource"]
        now = live.get(it["id"])
        if now is None:
            failed(it["id"], name, "Not in PCD any more, or no longer a deleted tenant's")
        elif now["verdict"] != "orphaned":
            failed(it["id"], name, f"In use now: {now['evidence']}")
        elif now["blocked"]:
            failed(it["id"], name, now["blocked"])
        else:
            try:
                _clean(conn, now)
            except os_exc.SDKException as e:
                failed(it["id"], name, getattr(e, "details", None) or str(e))
                continue
            dirty = True
            out["cleaned"].append(it["id"])
            db.event_log("deleted_owner_cleanup", f"Cleaned up {name}", level="success",
                         detail=f"Deleted tenant {it['project_id']}", component="Reclamation")
    return out


@router.post("/deleted_owner/cleanup")
async def clean_up_deleted_owner(body: CleanupRequest,
                                 conn: openstack.connection.Connection = Depends(user_connection)):
    """Clean up network resources of deleted tenants (irreversible), with the signed-in user's
    token. Each must have been listed as orphaned at the last collection, Keystone must still
    answer 404 for its tenant, and the same rules run on what PCD has now must still call it
    orphaned and not blocked. In cleanup order: floating IPs, ports, routers (interfaces
    detached, gateway cleared), subnets and networks (deleted tenants' idle routers detached,
    orphaned ports deleted), security groups. Returns `cleaned` ids and `failed` with why."""
    return await asyncio.to_thread(_clean_up, conn, body.ids)
