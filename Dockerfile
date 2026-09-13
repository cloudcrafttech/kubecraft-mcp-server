# ─── Stage 1: Install Python dependencies ─────────────────────────
FROM python:3.11-slim AS builder

WORKDIR /build
COPY pyproject.toml .
COPY kubecraft_mcp/ kubecraft_mcp/
RUN pip install --no-cache-dir --prefix=/install .

# ─── Stage 2: Compile .py → .pyc bytecode only ────────────────────
FROM python:3.11-slim AS compiler

WORKDIR /compile
COPY kubecraft_mcp/ kubecraft_mcp/

# Compile all .py to optimized .pyc, then strip sources
RUN python -m compileall -b -f -q kubecraft_mcp/ && \
    find kubecraft_mcp -name '*.py' -delete && \
    echo "Source files stripped"

# ─── Stage 3: Build the React UI ──────────────────────────────────
FROM node:20-slim AS ui-builder

WORKDIR /ui
# Lockfile-aware install — copies package.json (and lock if present) and installs.
COPY ui/package.json ui/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

# Copy source last so dependency cache is preserved across edits
COPY ui/ .

RUN npm run build

# ─── Stage 4: Production image (hardened) ─────────────────────────
FROM python:3.11-slim

# System deps: fonts for Pillow, helm binary
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core curl \
    && curl -fsSL https://get.helm.sh/helm-v3.17.3-linux-amd64.tar.gz \
       | tar xz -C /usr/local/bin --strip-components=1 linux-amd64/helm \
    && apt-get purge -y curl && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

# Python package dependencies (third-party libs)
COPY --from=builder /install /usr/local

# Non-root user with no login shell
RUN useradd -m -s /usr/sbin/nologin mcp

WORKDIR /app

# Compiled bytecode — no .py source
COPY --from=compiler --chown=mcp:mcp /compile/kubecraft_mcp/ kubecraft_mcp/

# Built UI assets — served by the FastAPI app under /
COPY --from=ui-builder --chown=mcp:mcp /ui/dist /app/ui/dist

RUN mkdir -p /home/mcp/.kubecraft && chown mcp:mcp /home/mcp/.kubecraft \
    && mkdir -p /output && chown mcp:mcp /output

# ── Hardening ─────────────────────────────────────────────────────
RUN pip uninstall -y pip setuptools 2>/dev/null || true; \
    rm -rf /usr/local/lib/python3.11/ensurepip \
           /usr/local/bin/pip /usr/local/bin/pip3 \
           /usr/local/bin/easy_install; \
    find /usr/local/lib/python3.11/site-packages/kubecraft_mcp \
      -name '*.py' ! -name '__init__.py' -delete 2>/dev/null || true; \
    rm -f /bin/bash /usr/bin/bash 2>/dev/null || true; \
    rm -f /usr/bin/wget /usr/bin/curl /usr/bin/nc /usr/bin/ncat 2>/dev/null || true

USER mcp

# OCI image labels — surfaced by Docker Hub, Docker MCP Toolkit, and registry
# scanners. Keep `image.source` and `image.url` accurate after any repo move
# so the catalog tile and "View source" links work.
LABEL org.opencontainers.image.title="KubeCraft MCP Server (Community Edition)" \
      org.opencontainers.image.description="KubeCraft MCP Community Edition: open-source (MIT) Kubernetes MCP server with 73 tools for cluster discovery, workloads, diagnostics, RBAC and NetworkPolicy inspection, GitOps detection (ArgoCD/Flux/Tekton), GPU readiness, and Mermaid/PNG diagrams, plus a built-in chat UI. KubeCraft Pro is a separate add-on." \
      org.opencontainers.image.vendor="CloudCraft Labs" \
      org.opencontainers.image.authors="Venkat Namala <venkat.namala@gmail.com>" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/cloudcrafttech/kubecraft-mcp-server" \
      org.opencontainers.image.url="https://cloudcraftlabs.io" \
      org.opencontainers.image.documentation="https://github.com/cloudcrafttech/kubecraft-mcp-server/blob/main/README.md" \
      org.opencontainers.image.version="0.2.0"

VOLUME ["/home/mcp/.kube", "/home/mcp/.kubecraft", "/output"]

# Default mode: stdio MCP (preserves existing `docker run -i` integrations).
# Set KUBECRAFT_MODE=http (or pass --http) to launch the FastAPI web UI on :8080.
ENV KUBECRAFT_MODE=stdio
EXPOSE 8080

ENTRYPOINT ["python", "-m", "kubecraft_mcp"]
