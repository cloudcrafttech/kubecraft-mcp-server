# Submitting KubeCraft to the Docker MCP Catalog

This file is the operator runbook for opening the catalog PR. It assumes the
artifacts under `catalog/kubecraft-mcp/` (server.yaml, tools.json, readme.md)
are the source of truth — they get copied verbatim into our fork of
`docker/mcp-registry`.

We submit **one tile**:

| Tile name              | Tools | Audience                                        |
|------------------------|------:|-------------------------------------------------|
| `kubecraft-mcp`        | 73    | Community Edition (MIT) — read-mostly K8s ops   |

The tile points to the Community Edition image (`mcp/kubecraft-mcp`), which
contains only these 73 tools. KubeCraft Pro is a separately licensed add-on
distributed privately — it is not submitted to the public catalog and its
image is never published to public Docker Hub.

Repository: https://github.com/cloudcrafttech/kubecraft-mcp-server

## Pre-flight checklist

Run through these before forking the registry:

- [ ] `LICENSE` file exists in repo root (MIT) — required by the catalog PR
      template's "Open Source" check.
- [ ] All `<REPO_URL>` and `<COMMIT_SHA>` placeholders in
      `catalog/kubecraft-mcp/server.yaml` have been replaced
      (`<REPO_URL>` → `cloudcrafttech/kubecraft-mcp-server`).
- [ ] `kubecraft_mcp/assets/logo.png` is committed and reachable via
      `https://raw.githubusercontent.com/cloudcrafttech/kubecraft-mcp-server/main/kubecraft_mcp/assets/logo.png`
      (open it in a browser to confirm).
- [ ] Repo is on the GitHub URL referenced in `source.project`
      (https://github.com/cloudcrafttech/kubecraft-mcp-server) — Docker pins to
      a specific commit on that URL, and changing it later is messy.
- [ ] Latest commit you want pinned is pushed to `main`.
- [ ] Image builds locally (`docker build -t mcp/kubecraft-mcp .`) and the
      stdio MCP entrypoint runs (`docker run --rm -i mcp/kubecraft-mcp` —
      should accept JSON-RPC over stdin without crashing).

## One-time setup

```bash
# 1. Install Task (https://taskfile.dev/) — Docker uses it for the registry workflow
brew install go-task        # macOS
# or: sh -c "$(curl --location https://taskfile.dev/install.sh)" -- -d -b ~/.local/bin

# 2. Install Go 1.24+ — required for the registry's validation tools
brew install go             # macOS
```

## Step-by-step submission

### 1. Fork docker/mcp-registry

```bash
gh repo fork docker/mcp-registry --clone --remote
cd mcp-registry
```

### 2. Copy our manifests in

```bash
KUBECRAFT_REPO=/path/to/kubecraft-mcp-server   # adjust

mkdir -p servers/kubecraft-mcp
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp/server.yaml  servers/kubecraft-mcp/
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp/tools.json   servers/kubecraft-mcp/
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp/readme.md    servers/kubecraft-mcp/
```

### 3. Run the registry's validators

```bash
task validate -- --name kubecraft-mcp

# This exercises the JSON Schema for server.yaml + tools.json. Fix any errors
# it reports — the most common ones are missing `category`, malformed
# `parameters.type`, or unknown tags.
```

### 4. Build catalog tarball locally + import into Docker Desktop

```bash
# Docker hosts the image as mcp/kubecraft-mcp
task build -- --tools kubecraft-mcp
task catalog -- kubecraft-mcp
docker mcp catalog import $PWD/catalogs/kubecraft-mcp/catalog.yaml
```

Open Docker Desktop → MCP Toolkit. You should see the tile. Install it,
configure the kubeconfig path, and verify a tool (e.g. `get_cluster_info`)
returns cluster data.

When you're done testing:

```bash
docker mcp catalog reset
```

### 5. Open the PR

```bash
git checkout -b add-kubecraft-mcp
git add servers/kubecraft-mcp
git commit -m "Add KubeCraft MCP server (Community Edition)"
git push -u origin add-kubecraft-mcp

gh pr create --repo docker/mcp-registry \
  --title "Add KubeCraft (Community Edition)" \
  --body "$(cat ../catalog/PR_BODY.md)"
```

If reviewers need a cluster to test against, share a kubeconfig via
[the test-credentials form](https://forms.gle/6Lw3nsvu2d6nFg8e6) linked from
the registry's CONTRIBUTING.md. No license key is needed.

### 6. Address review feedback

Docker reviews submissions manually (1–2 weeks typical). Most common
review-blocking issues:

- **`task build --tools` fails** — happens when a server needs config to list
  tools. We avoided this by shipping a static `tools.json`.
- **Missing license** — the LICENSE file must be in the source repo, not just
  declared in metadata.
- **Image too large** — KubeCraft's image includes Helm + Pillow fonts; on the
  larger side but acceptable. If they push back, we can move Helm to a
  lazy-fetched cache directory.

Once approved, the tile appears at:
- https://hub.docker.com/mcp
- Docker Desktop's MCP Toolkit
- `mcp/kubecraft-mcp` namespace on Docker Hub (Docker builds and signs)

## What goes into the PR description

See `catalog/PR_BODY.md`.
