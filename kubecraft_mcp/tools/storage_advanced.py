"""Advanced storage tools: CSI drivers, VolumeSnapshots, and storage capacity analysis (read-only)."""

from __future__ import annotations

from typing import Optional

from kubernetes.client import StorageV1Api

from kubecraft_mcp.k8s.client import get_client
from kubecraft_mcp.k8s.formatters import age, format_table, truncate

_MAX_ROWS = 150
_SNAPSHOT_GROUP = "snapshot.storage.k8s.io"


def list_csi_drivers() -> str:
    """List installed CSI drivers with their capabilities and node readiness."""
    k = get_client()
    storage = StorageV1Api(k.api_client)
    lines: list[str] = ["## CSI Drivers", ""]

    # ── CSIDrivers ───────────────────────────────────────────────────
    try:
        drivers = storage.list_csi_driver().items
    except Exception as exc:
        return f"Error listing CSIDrivers: {exc}"

    if not drivers:
        lines.append("No CSIDriver resources found on this cluster.")
        return "\n".join(lines)

    rows: list[list[str]] = []
    for drv in drivers:
        name = drv.metadata.name or "?"
        spec = drv.spec
        caps: list[str] = []
        if spec:
            if spec.attach_required is False:
                caps.append("skip-attach")
            if spec.pod_info_on_mount:
                caps.append("pod-info")
            if spec.storage_capacity:
                caps.append("capacity-tracking")
            vm = spec.volume_lifecycle_modes or []
            if vm:
                caps.append(",".join(str(m) for m in vm))
            if getattr(spec, "fs_group_policy", None):
                caps.append(f"fsGroup:{spec.fs_group_policy}")
            if getattr(spec, "se_linux_mount", None):
                caps.append("selinux-mount")
        rows.append([name, "; ".join(caps) or "—", age(drv.metadata.creation_timestamp)])

    rows.sort(key=lambda r: r[0])
    lines.append(format_table(["DRIVER", "CAPABILITIES", "AGE"], rows))
    lines.append("")

    # ── CSINodes (per-node driver readiness) ─────────────────────────
    try:
        csi_nodes = storage.list_csi_node().items
    except Exception:
        csi_nodes = []

    if csi_nodes:
        node_rows: list[list[str]] = []
        for cn in csi_nodes:
            node_name = cn.metadata.name or "?"
            for drv_info in cn.spec.drivers or []:
                d_name = drv_info.name or "?"
                node_id = truncate(drv_info.node_id or "—", 40)
                topo_keys = drv_info.topology_keys or []
                node_rows.append([
                    node_name,
                    d_name,
                    node_id,
                    ", ".join(topo_keys) if topo_keys else "—",
                ])
        if node_rows:
            node_rows.sort(key=lambda r: (r[0], r[1]))
            lines.append("### CSI node registrations")
            lines.append(format_table(
                ["NODE", "DRIVER", "NODE_ID", "TOPOLOGY_KEYS"],
                node_rows[:_MAX_ROWS],
            ))
            if len(node_rows) > _MAX_ROWS:
                lines.append(f"*(Showing {_MAX_ROWS} of {len(node_rows)} registrations.)*")

    lines.append("")
    lines.append(
        "**Capabilities:** `skip-attach` = no ControllerPublish needed; "
        "`capacity-tracking` = CSIStorageCapacity objects published; "
        "`pod-info` = mount receives pod metadata."
    )
    return "\n".join(lines).strip()






def _parse_quantity(q: str) -> float:
    """Parse a Kubernetes resource quantity string to bytes."""
    if not q:
        return 0
    q = str(q).strip()
    suffixes = {
        "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4, "Pi": 1024**5,
        "k": 1000, "M": 1000**2, "G": 1000**3, "T": 1000**4, "P": 1000**5,
        "m": 0.001,
    }
    for suffix, mult in sorted(suffixes.items(), key=lambda x: -len(x[0])):
        if q.endswith(suffix):
            try:
                return float(q[:-len(suffix)]) * mult
            except ValueError:
                return 0
    try:
        return float(q)
    except ValueError:
        return 0


def _fmt_bytes(b: float) -> str:
    """Format bytes as a human-readable string."""
    if b <= 0:
        return "0"
    for unit in ("B", "Ki", "Mi", "Gi", "Ti"):
        if b < 1024:
            return f"{b:.1f} {unit}" if b != int(b) else f"{int(b)} {unit}"
        b /= 1024
    return f"{b:.1f} Pi"
