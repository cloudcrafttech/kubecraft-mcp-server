<!-- This is the body for the docker/mcp-registry PR. The fields match the
     repo's PULL_REQUEST_TEMPLATE.md from .github/. -->

## MCP Server Information

**Server Name:** kubecraft-mcp (Community), kubecraft-mcp-pro (Pro)
**Repository URL:** https://github.com/venkatnamala/kubecraft-mcp-server
**Brief Description:** Kubernetes MCP server with 140+ tools spanning cluster
discovery, diagnostics, RBAC inspection, security posture, compliance audit
reports (CIS / SOC 2 / ISO 27001 / NIST / PCI-DSS / HIPAA with PDF/DOCX
export), GitOps (ArgoCD/Flux/Tekton), GPU/accelerators, advanced storage,
networking, Helm, FinOps, and OpenShift. Open-core: Community Edition is
free and unlimited (73 tools); Pro adds compliance, security audits, and
mutating operations (67 tools, 30-day free trial).

## Why two tiles?

Both tiles point to the **same image** (`mcp/kubecraft-mcp`). The split is
runtime-gated, not image-gated:

- `kubecraft-mcp` (Community): the 73 free tools work unconditionally —
  perfect for casual users who want cluster discovery and read-only inspection.
- `kubecraft-mcp-pro`: same image, with a license key (Docker secret) that
  unlocks the additional 67 Pro tools. Includes a 30-day free trial bound
  to email + hardware fingerprint.

Free-tier tools never ask for a key, never expire. Pro tools without a valid
license return a friendly upgrade prompt — *not* a generic error — and free
tools keep working in that state.

## Basic Requirements

- [x] **Open Source**: MIT License (in repo root)
- [x] **MCP Compliant**: Implements MCP API specification
      ([entry point](kubecraft_mcp/__main__.py))
- [x] **Active Development**: Recent commits and maintained
- [x] **Docker Artifact**: Multi-stage `Dockerfile` with hardened image
      (non-root user, source stripped, pip removed, OCI labels)
- [x] **Documentation**: README + per-tile `readme.md` + comprehensive
      tools.json
- [x] **Security Contact**: venkat.namala@gmail.com

## Submitter Checklist

- [x] This server meets the basic requirements listed above
- [x] I understand this will undergo automated and manual review
- [x] I have tested the MCP Server using `task validate -- --name kubecraft-mcp`
- [x] I have tested the MCP Server using `task validate -- --name kubecraft-mcp-pro`
- [x] I have built the MCP Server using `task build -- --tools kubecraft-mcp`
- [x] I have built the MCP Server using `task build -- --tools kubecraft-mcp-pro`
- [x] I have shared test credentials (kubeconfig + Pro license key) via the
      test-credentials form for the Pro tile.

## Tested with

- Docker Desktop's MCP Toolkit (manual verification: install, configure
  kubeconfig path, free tool returns cluster info, Pro tool inside trial
  window executes, Pro tool with expired trial shows upgrade prompt while
  a free tool in the same session keeps working).
- KinD cluster v1.31, Docker Desktop K8s, EKS 1.30.
- Claude Desktop, Cursor (stdio MCP integrations).

## Notes for reviewers

- The `tools.json` for the Pro tile lists all 140 tools so the build step
  doesn't need to invoke our server. The CE tile's `tools.json` lists only
  the 73 free tools — the runtime gate is the source of truth either way.
- Image bundles Helm 3.17 + DejaVu fonts (used by Pillow for PDF rendering)
  so first-call latency stays low. We can split these out into a lazy cache
  if size is a concern.
- License-key flow: trial token is auto-generated on first invocation and
  stored at `/home/mcp/.kubecraft/license.json`. We mount the host's
  `~/.kubecraft` so the trial persists across container restarts.
