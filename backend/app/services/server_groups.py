"""Nova server groups: listing them with their members, and whether the members are placed as
the policy asks."""

from __future__ import annotations

from collections import Counter

import openstack

HARD = {"affinity", "anti-affinity"}


def list_all(conn) -> list:
    """Every tenant's server groups, with their members.

    Nova's list with all_projects returns an empty member list for a group outside the caller's
    project (PCD: anything not in the install project), though the group by id has them. So a
    group listed without members is fetched again by id; one deleted in between is left out."""
    out = []
    for g in conn.compute.server_groups(all_projects=True):
        if not g.member_ids:
            try:
                g = conn.compute.get_server_group(g.id)
            except openstack.exceptions.NotFoundException:
                continue
        out.append(g)
    return out


def check(policy: str | None, members: list[dict], rules: dict | None = None) -> dict:
    """{status, detail}: status is "empty", "ok", "violated" (a hard policy is broken) or
    "not_satisfied" (a soft policy couldn't be met). Members are {host, ...}; unscheduled
    members (no host) are ignored."""
    if not members:
        return {"status": "empty", "detail": "No members"}
    per_host = Counter(m["host"] for m in members if m.get("host"))
    if not per_host:
        return {"status": "ok", "detail": "No member is placed yet"}
    base = (policy or "").removeprefix("soft-")
    broken = "violated" if policy in HARD else "not_satisfied"

    if base == "anti-affinity":
        limit = int((rules or {}).get("max_server_per_host") or 1)
        crowded = {h: n for h, n in per_host.items() if n > limit}
        if crowded:
            hosts = ", ".join(f"{h} ({n})" for h, n in sorted(crowded.items()))
            return {"status": broken, "detail": f"More than {limit} per host on {hosts}"}
        return {"status": "ok", "detail": f"Spread over {len(per_host)} hosts"}

    if base == "affinity":
        if len(per_host) > 1:
            return {"status": broken, "detail": f"Members are on {len(per_host)} hosts"}
        return {"status": "ok", "detail": "All on one host"}

    return {"status": "ok", "detail": f"Policy {policy or 'unknown'}"}
