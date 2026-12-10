// Each category's table columns and its sheet in the Export All workbook.
import type React from "react";
import { ItemLink } from "../../components/DetailPage";
import { formatPct, formatRate } from "../../components/format";
import type { Cell } from "../inventory/exports";
import { fmtDate, fmtSize } from "../inventory/format";
import { detailPath, type Kind } from "../inventory/kinds";
import { ageDays, ageText, type CategoryKey } from "./model";

export interface Ctx { tenant: (id?: string | null) => string; host: (id?: string | null) => string }

export interface Column {
  label: string;
  /** Field to sort by; none = not sortable. */
  sort?: string;
  render: (i: any, ctx: Ctx) => React.ReactNode;
  /** Its value in the Export All workbook; none = not exported. */
  cell?: (i: any, ctx: Ctx) => Cell;
}

const muted = (t = "—") => <span className="text-muted">{t}</span>;
const link = (kind: Kind, id: string | null | undefined, label: React.ReactNode) =>
  id ? <ItemLink to={detailPath(kind, id)}>{label}</ItemLink> : label;
const badge = (text: string, cls = "badge-neutral") => <span className={`badge ${cls}`}>{text}</span>;

const tenant: Column = {
  label: "Tenant", sort: "project_id",
  render: (i, c) => (i.project_id ? c.tenant(i.project_id) : i.project_name ?? muted()),
  cell: (i, c) => (i.project_id ? c.tenant(i.project_id) : i.project_name ?? ""),
};

/** How long it has been a candidate: since PCD Ops first saw it, or earlier when PCD's own
 *  timestamps say so (a stop, a detach). */
function since(label: string): Column {
  return {
    label, sort: "since",
    render: i => (
      <span title={i.since ? `Since ${new Date(i.since.endsWith("Z") ? i.since : `${i.since}Z`).toLocaleString()}${
        i.since === i.first_seen ? " (first seen by PCD Ops)" : ""}` : undefined}>
        {ageText(ageDays(i.since))}
      </span>),
    cell: i => ageDays(i.since) ?? "",
  };
}

const ram = (mb?: number) => (mb ? `${Math.round(mb / 1024)} GB` : "—");

const ORPHAN_KIND: Record<string, [string, string]> = {
  unknown: ["Unknown to PCD", "badge-error"],
  missing: ["Missing from host", "badge-error"],
  owner_deleted: ["Owner deleted", "badge-warn"],
};
const PORT_KIND: Record<string, string> = { unbound: "Unbound", vm_gone: "VM gone", router_gone: "Router gone" };

/** Network resources of deleted tenants: what each row is, and how it's linked. */
export const RESOURCE: Record<string, [string, Kind | null]> = {
  network: ["Network", "networks"], subnet: ["Subnet", null], router: ["Router", null],
  port: ["Port", null], security_group: ["Security group", "security_groups"],
  floating_ip: ["Floating IP", "floating_ips"],
};
const DEPENDENT: Record<string, string> = {
  router_gateway: "router gateway", router_interface: "router interface", vm: "VM",
  floating_ip: "floating IP", port: "port", network: "network",
};

/** The tenant a deleted tenant's item had: Keystone has no name for it any more. */
const deletedTenant: Column = {
  label: "Deleted tenant", sort: "project_id",
  render: i => <span className="text-mono" style={{ fontSize: 11 }} title={i.project_id}>{i.project_id?.slice(0, 8)}</span>,
  cell: i => i.project_id,
};

/** What the row is: segment, external, RBAC and subnets for a network. */
function resourceDetail(i: any): string {
  switch (i.resource) {
    case "network": {
      const seg = [i.network_type, i.physical_network && `physnet ${i.physical_network}`,
        i.segmentation_id != null && `segment ${i.segmentation_id}`].filter(Boolean).join(" · ");
      const rbac = (i.rbac ?? []).map((x: any) => `RBAC ${x.action} → ${x.target_project_id === "*" ? "all tenants" : x.target_project_id}`);
      const subnets = (i.subnets ?? []).map((x: any) => `${x.name || "subnet"} ${x.cidr}${x.gateway_ip ? ` gw ${x.gateway_ip}` : ""}${x.pools?.length ? ` pool ${x.pools.join(", ")}` : ""}`);
      return [seg, i.external && "external", i.shared && "shared", ...rbac, ...subnets].filter(Boolean).join("; ");
    }
    case "subnet": return `${i.cidr ?? ""} on ${i.network_name || i.network_id?.slice(0, 8)}`;
    case "router": return i.gateway_network_id ? `gateway on ${i.gateway_network_name || i.gateway_network_id.slice(0, 8)}` : "no gateway";
    case "port": return `${(i.ips ?? []).join(", ")} on ${i.network_name || i.network_id?.slice(0, 8)}`;
    default: return "";
  }
}

/** "router gateway vdi-router (vdi) 172.20.0.192" — what depends on it, and who owns that. */
function dependentText(d: any, ctx: Ctx): string {
  const owner = d.project_id ? ` (${ctx.tenant(d.project_id)})` : "";
  const ips = d.ips?.length ? ` ${d.ips.join(", ")}` : "";
  const vms = d.kind === "network" ? `, ${d.vms} VM${d.vms === 1 ? "" : "s"}` : "";
  return `${DEPENDENT[d.kind] ?? d.kind} ${d.name}${owner}${ips}${vms}: ${d.in_use ? "in use" : "orphaned"}, ${d.evidence}`;
}

export const COLUMNS: Record<CategoryKey, Column[]> = {
  stopped_servers: [
    { label: "VM", sort: "name", render: i => link("servers", i.id, <strong>{i.name}</strong>), cell: i => i.name },
    { label: "Status", sort: "status", render: i => badge(i.status), cell: i => i.status },
    tenant,
    { label: "vCPUs", sort: "vcpus", render: i => i.vcpus || muted(), cell: i => i.vcpus },
    { label: "RAM", sort: "ram_mb", render: i => ram(i.ram_mb), cell: i => Math.round((i.ram_mb ?? 0) / 1024) },
    { label: "Attached disks", sort: "attached_disk_gb", render: i => (i.attached_disk_gb ? fmtSize(i.attached_disk_gb) : muted()), cell: i => i.attached_disk_gb },
    since("Stopped for"),
  ],
  idle_servers: [
    { label: "VM", sort: "name", render: i => link("servers", i.id, <strong>{i.name}</strong>), cell: i => i.name },
    tenant,
    { label: "vCPUs", sort: "vcpus", render: i => i.vcpus || muted(), cell: i => i.vcpus },
    { label: "RAM", sort: "ram_mb", render: i => ram(i.ram_mb), cell: i => Math.round((i.ram_mb ?? 0) / 1024) },
    { label: "CPU (p95)", sort: "cpu_pct", render: i => formatPct(i.cpu_pct), cell: i => i.cpu_pct },
    { label: "Network (p95)", sort: "net_bps", render: i => formatRate(i.net_bps), cell: i => i.net_bps },
    { label: "IOPS (p95)", sort: "iops", render: i => (i.iops == null ? "—" : i.iops.toFixed(2)), cell: i => i.iops },
    since("Idle for"),
  ],
  orphaned_vms: [
    { label: "VM", sort: "name", render: i => (i.kind === "unknown" ? <strong>{i.name}</strong> : link("servers", i.id, <strong>{i.name}</strong>)), cell: i => i.name },
    { label: "Problem", sort: "kind", render: i => badge(...(ORPHAN_KIND[i.kind] ?? [i.kind, "badge-neutral"])), cell: i => ORPHAN_KIND[i.kind]?.[0] ?? i.kind },
    { label: "Details", render: i => <span style={{ fontSize: 12 }}>{i.reason}</span>, cell: i => i.reason },
    { label: "Host", sort: "hypervisor_id", render: (i, c) => (i.hypervisor_id ? link("hypervisors", i.hypervisor_id, c.host(i.hypervisor_id)) : muted()), cell: (i, c) => (i.hypervisor_id ? c.host(i.hypervisor_id) : "") },
    tenant,
    { label: "UUID", render: i => <span className="text-mono" style={{ fontSize: 11 }}>{i.id}</span>, cell: i => i.id },
    since("Seen for"),
  ],
  empty_server_groups: [
    { label: "Server group", sort: "name", render: i => link("server_groups", i.id, <strong>{i.name}</strong>), cell: i => i.name },
    { label: "Policy", sort: "policy", render: i => i.policy ?? muted(), cell: i => i.policy },
    tenant,
    since("Empty for"),
  ],
  unattached_volumes: [
    { label: "Volume", sort: "name", render: i => link("volumes", i.id, <strong>{i.name}</strong>), cell: i => i.name },
    { label: "Size", sort: "size", render: i => fmtSize(i.size), cell: i => i.size },
    { label: "Type", sort: "volume_type", render: i => i.volume_type ?? muted(), cell: i => i.volume_type },
    { label: "Note", sort: "kind", render: i => (i.kind === "image_store"
        ? <span className="badge badge-warn" title="Glance keeps image data in this volume, and the image is gone">Image store, image deleted</span>
        : i.is_bootable ? badge("bootable", "badge-info") : muted()),
      cell: i => (i.kind === "image_store" ? "Glance image store volume; image deleted" : i.is_bootable ? "bootable" : "") },
    tenant,
    { label: "Created", sort: "created_at", render: i => fmtDate(i.created_at), cell: i => fmtDate(i.created_at) },
    since("Unattached for"),
  ],
  unused_images: [
    { label: "Image", sort: "name", render: i => link("images", i.id, <strong>{i.name}</strong>), cell: i => i.name },
    { label: "Type", sort: "kind", render: i => (i.kind === "snapshot" ? badge(`snapshot · ${i.snapshot_type}`, "badge-provisioning") : badge("image")),
      cell: i => (i.kind === "snapshot" ? `snapshot (${i.snapshot_type})` : "image") },
    { label: "Visibility", sort: "visibility", render: i => i.visibility, cell: i => i.visibility },
    { label: "Size", sort: "size_gb", render: i => (i.size_gb > 0 ? fmtSize(i.size_gb) : muted()), cell: i => i.size_gb },
    { label: "Protected", sort: "is_protected", render: i => (i.is_protected ? badge("protected", "badge-info") : muted()), cell: i => (i.is_protected ? "Yes" : "No") },
    tenant,
    { label: "Created", sort: "created_at", render: i => fmtDate(i.created_at), cell: i => fmtDate(i.created_at) },
    since("Unused for"),
  ],
  unused_floating_ips: [
    { label: "Address", sort: "floating_ip_address", render: i => link("floating_ips", i.id, <span className="text-mono">{i.floating_ip_address}</span>), cell: i => i.floating_ip_address },
    tenant,
    since("Unused for"),
  ],
  orphaned_ports: [
    { label: "Port", sort: "name", render: i => <strong>{i.name}</strong>, cell: i => i.name },
    { label: "Problem", sort: "kind", render: i => badge(PORT_KIND[i.kind] ?? i.kind, i.kind === "unbound" ? "badge-neutral" : "badge-warn"), cell: i => PORT_KIND[i.kind] ?? i.kind },
    { label: "IPs", render: i => <span className="text-mono" style={{ fontSize: 11 }}>{(i.fixed_ips ?? []).join(", ") || "—"}</span>, cell: i => (i.fixed_ips ?? []).join("; ") },
    { label: "Network", sort: "network_id", render: i => link("networks", i.network_id, <span className="text-mono" style={{ fontSize: 11 }}>{i.network_id?.slice(0, 8)}</span>), cell: i => i.network_id },
    { label: "Was attached to", render: i => (i.device_id ? <span className="text-mono" style={{ fontSize: 11 }} title={i.device_owner}>{i.device_id.slice(0, 8)}</span> : muted()), cell: i => i.device_id },
    tenant,
    { label: "Created", sort: "created_at", render: i => fmtDate(i.created_at), cell: i => fmtDate(i.created_at) },
    since("Orphaned for"),
  ],
  unused_routers: [
    { label: "Router", sort: "name", render: i => <strong>{i.name}</strong>, cell: i => i.name },
    { label: "Why", sort: "reason", render: i => i.reason, cell: i => i.reason },
    { label: "Interfaces", render: i => (i.interfaces ?? []).length || muted("none"), cell: i => (i.interfaces ?? []).length },
    { label: "Gateway", sort: "gateway", render: i => (i.gateway ? "Yes" : muted("No")), cell: i => (i.gateway ? "Yes" : "No") },
    tenant,
    since("Unused for"),
  ],
  unused_networks: [
    { label: "Network", sort: "name", render: i => link("networks", i.id, <strong>{i.name}</strong>), cell: i => i.name },
    { label: "Subnets", sort: "subnets", render: i => i.subnets, cell: i => i.subnets },
    { label: "Routers", render: i => (i.routers ?? []).length || muted("none"), cell: i => (i.routers ?? []).length },
    { label: "Shared", sort: "shared", render: i => (i.shared ? badge("shared", "badge-info") : muted("No")), cell: i => (i.shared ? "Yes" : "No") },
    tenant,
    { label: "Created", sort: "created_at", render: i => fmtDate(i.created_at), cell: i => fmtDate(i.created_at) },
    since("Without VMs for"),
  ],
  deleted_owner_network: [
    { label: "Name", sort: "name", render: i => {
        const kind = RESOURCE[i.resource]?.[1];
        return kind ? link(kind, i.id, <strong>{i.name}</strong>) : <strong>{i.name}</strong>;
      }, cell: i => i.name },
    { label: "Type", sort: "resource", render: i => badge(RESOURCE[i.resource]?.[0] ?? i.resource), cell: i => RESOURCE[i.resource]?.[0] ?? i.resource },
    { label: "Verdict", sort: "verdict", render: i => (
        <div style={{ fontSize: 12 }}>
          {i.verdict === "in_use" ? badge("In use", "badge-error")
            : i.blocked ? <span className="badge badge-warn" title={i.blocked}>Orphaned · blocked</span>
            : badge("Orphaned", "badge-neutral")}
          <div className="text-muted" style={{ marginTop: 2 }}>{i.evidence}</div>
        </div>),
      cell: i => `${i.verdict === "in_use" ? "In use" : i.blocked ? "Orphaned, blocked" : "Orphaned"}: ${i.evidence}` },
    { label: "Details", render: i => <span style={{ fontSize: 12 }}>{resourceDetail(i) || muted()}</span>, cell: i => resourceDetail(i) },
    { label: "Depends on it", render: (i, c) => (i.dependents?.length
        ? <div style={{ fontSize: 12 }}>{i.dependents.map((d: any, n: number) => <div key={n}>{dependentText(d, c)}</div>)}</div>
        : muted("nothing")),
      cell: (i, c) => (i.dependents ?? []).map((d: any) => dependentText(d, c)).join("; ") },
    deletedTenant,
    { label: "What to do", render: i => (
        <span style={{ fontSize: 12 }}>{i.blocked && <strong>{i.blocked[0].toUpperCase() + i.blocked.slice(1)}. </strong>}{i.remediation}</span>),
      cell: i => (i.blocked ? `${i.blocked}. ${i.remediation}` : i.remediation) },
    since("Seen for"),
  ],
  deleted_tenants: [
    { label: "Tenant ID", sort: "id", render: i => <span className="text-mono" style={{ fontSize: 11 }}>{i.id}</span>, cell: i => i.id },
    { label: "Still owns", render: i => <span style={{ fontSize: 12 }}>{i.reason?.replace(/^.*still owns /, "")}</span>,
      cell: i => i.reason?.replace(/^.*still owns /, "") },
    { label: "Resources", sort: "total", render: i => i.total, cell: i => i.total },
    since("Seen for"),
  ],
  empty_tenants: [
    { label: "Tenant", sort: "name", render: i => <strong>{i.name}</strong>, cell: i => i.name },
    { label: "Enabled", sort: "enabled", render: i => (i.enabled ? "Yes" : muted("No")), cell: i => (i.enabled ? "Yes" : "No") },
    { label: "Role assignments", sort: "role_assignments", render: i => i.role_assignments, cell: i => i.role_assignments },
    { label: "Description", render: i => i.description || muted(), cell: i => i.description },
    { label: "", render: i => (i.system ? badge("system") : null) },
    since("Empty for"),
  ],
};

export function sheetFor(cat: CategoryKey, items: any[], ctx: Ctx): { headers: string[]; rows: Cell[][] } {
  const cols = COLUMNS[cat].filter(c => c.cell);
  return {
    headers: [...cols.map(c => (c.sort === "since" ? `${c.label} (days)` : c.label)), "Reason", "ID"],
    rows: items.map(i => [...cols.map(c => c.cell!(i, ctx)), i.reason ?? "", i.id]),
  };
}
