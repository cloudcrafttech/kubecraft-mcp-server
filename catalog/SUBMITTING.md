# Submitting KubeCraft to the Docker MCP Catalog

This file is the operator runbook for opening the catalog PR. It assumes the
artifacts under `catalog/` (server.yaml, tools.json, readme.md per tile) are
the source of truth — they get copied verbatim into our fork of
`docker/mcp-registry`.

We submit **two tiles**:

| Tile name              | Tools | Audience                                        |
|------------------------|------:|-------------------------------------------------|
| `kubecraft-mcp`        | 73    | Free Community Edition — read-mostly K8s ops    |
| `kubecraft-mcp-pro`    | 140   | Paid tier — compliance, security, mutations     |

Both point to the same image (`mcp/kubecraft-mcp`). Pro tools are gated at
runtime by [licensing.PRO_TOOLS](../kubecraft_mcp/licensing.py); the gate
lives in `server.handle_call_tool`.

## Pre-flight checklist

Run through these before forking the registry:

- [ ] `LICENSE` file exists in repo root (MIT) — required by the catalog PR
      template's "Open Source" check.
- [ ] All `<REPO_URL>` and `<COMMIT_SHA>` placeholders in
      `catalog/kubecraft-mcp/server.yaml` and
      `catalog/kubecraft-mcp-pro/server.yaml` have been replaced.
- [ ] `kubecraft_mcp/assets/logo.png` is committed and reachable via
      `https://raw.githubusercontent.com/<REPO_URL>/main/kubecraft_mcp/assets/logo.png`
      (open it in a browser to confirm).
- [ ] Repo is on the GitHub URL referenced in `source.project` (do the rename
      *before* opening the catalog PR — Docker pins to a specific commit on
      that URL, and changing it later is messy).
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

# CE tile
mkdir -p servers/kubecraft-mcp
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp/server.yaml  servers/kubecraft-mcp/
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp/tools.json   servers/kubecraft-mcp/
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp/readme.md    servers/kubecraft-mcp/

# Pro tile
mkdir -p servers/kubecraft-mcp-pro
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp-pro/server.yaml  servers/kubecraft-mcp-pro/
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp-pro/tools.json   servers/kubecraft-mcp-pro/
cp $KUBECRAFT_REPO/catalog/kubecraft-mcp-pro/readme.md    servers/kubecraft-mcp-pro/
```

### 3. Run the registry's validators

```bash
task validate -- --name kubecraft-mcp
task validate -- --name kubecraft-mcp-pro

# These exercise the JSON Schema for server.yaml + tools.json. Fix any errors
# they report — the most common ones are missing `category`, malformed
# `parameters.type`, or unknown tags.
```

### 4. Build catalog tarball locally + import into Docker Desktop

```bash
# CE tile build (Docker hosts the image as mcp/kubecraft-mcp)
task build -- --tools kubecraft-mcp
task catalog -- kubecraft-mcp
docker mcp catalog import $PWD/catalogs/kubecraft-mcp/catalog.yaml

# Pro tile (same image, different tile)
task build -- --tools kubecraft-mcp-pro
task catalog -- kubecraft-mcp-pro
docker mcp catalog import $PWD/catalogs/kubecraft-mcp-pro/catalog.yaml
```

Open Docker Desktop → MCP Toolkit. You should see both tiles. Install one,
configure the kubeconfig path, and verify a free tool runs and a pro tool
returns the upgrade prompt (or works during the trial window).

When you're done testing:

```bash
docker mcp catalog reset
```

### 5. Open the PR

```bash
git checkout -b add-kubecraft-mcp
git add servers/kubecraft-mcp servers/kubecraft-mcp-pro
git commit -m "Add KubeCraft MCP server (Community + Pro tiles)"
git push -u origin add-kubecraft-mcp

gh pr create --repo docker/mcp-registry \
  --title "Add KubeCraft (Community + Pro)" \
  --body "$(cat ../catalog/PR_BODY.md)"
```

If your tiles need credentials Docker can use to test (kubeconfig + license
key), share them via [the test-credentials form](https://forms.gle/6Lw3nsvu2d6nFg8e6)
linked from the registry's CONTRIBUTING.md. Otherwise they may be unable to
reproduce a working call to a Pro tool during review.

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
- **Trial UX confusion** — if reviewers install Pro and try a tool before
  registering, the upgrade prompt should be self-explanatory. Manually run
  through this flow once before submitting.

Once approved, both tiles appear at:
- https://hub.docker.com/mcp
- Docker Desktop's MCP Toolkit
- `mcp/kubecraft-mcp` namespace on Docker Hub (Docker builds and signs)

## What goes into the PR description

See `catalog/PR_BODY.md`.
