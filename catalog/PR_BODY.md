<!-- This is the body for the docker/mcp-registry PR. The fields match the
     repo's PULL_REQUEST_TEMPLATE.md from .github/. -->

## MCP Server Information

**Server Name:** kubecraft-mcp (Community Edition)
**Repository URL:** https://github.com/cloudcrafttech/kubecraft-mcp-server
**Brief Description:** Kubernetes MCP server with 73 tools spanning cluster
discovery, workloads, diagnostics, RBAC and NetworkPolicy inspection, GitOps
detection (ArgoCD/Flux/Tekton), Helm (read-only), GPU readiness, OpenShift,
and Mermaid/PNG diagrams. Open source (MIT): every tool works with no license
key and no time limit.

## Scope of this submission

One tile, `kubecraft-mcp`, backed by the Community Edition image
(`mcp/kubecraft-mcp`). The image contains only the 73 Community tools — there
is no gated or hidden functionality, and no tool asks for a license key.

KubeCraft Pro is a separately licensed add-on that is distributed privately.
It is not part of this image and not part of this submission.

## Basic Requirements

- [x] **Open Source**: MIT License (in repo root)
- [x] **MCP Compliant**: Implements MCP API specification
      ([entry point](kubecraft_mcp/__main__.py))
- [x] **Active Development**: Recent commits and maintained
- [x] **Docker Artifact**: Multi-stage `Dockerfile` with hardened image
      (non-root user, source stripped, pip removed, OCI labels)
- [x] **Documentation**: README + tile `readme.md` + comprehensive
      tools.json
- [x] **Security Contact**: venkat.namala@gmail.com

## Submitter Checklist

- [x] This server meets the basic requirements listed above
- [x] I understand this will undergo automated and manual review
- [x] I have tested the MCP Server using `task validate -- --name kubecraft-mcp`
- [x] I have built the MCP Server using `task build -- --tools kubecraft-mcp`

## Tested with

- Docker Desktop's MCP Toolkit (manual verification: install, configure
  kubeconfig path, tools return cluster info).
- KinD cluster v1.31, Docker Desktop K8s, EKS 1.30.
- Claude Desktop, Cursor (stdio MCP integrations).

## Notes for reviewers

- The tile's `tools.json` lists all 73 tools — the complete tool surface of
  the image — so the build step doesn't need to invoke our server.
- Image bundles DejaVu fonts (used by Pillow for PNG diagrams) and the Helm
  3.17 CLI. We can split these out if size is a concern.
