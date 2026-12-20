# P20-W1: multi-arch base pinned by digest. The digest is the OCI index for
# python:3.11-slim, resolved from the registry on 2026-11-30; it covers both
# linux/amd64 and linux/arm64. Update it only by a recorded decision.
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /src
COPY pyproject.toml README.md LICENSE NOTICE AGENTS.md SKILL.md ./
COPY src ./src
COPY roles ./roles
COPY references ./references
COPY templates ./templates
COPY scripts ./scripts
COPY extensions ./extensions
COPY plugins/tw-status/index.ts plugins/tw-status/package.json plugins/tw-status/tui.tsx ./plugins/tw-status/
COPY .agents/skills ./.agents/skills
COPY skills ./skills
RUN python -m pip install --no-cache-dir pip==24.0 build==1.6.1 hatchling==1.25.0 packaging==24.1 pathspec==0.12.1 pluggy==1.5.0 trove-classifiers==2024.7.2 && \
    python -m build --wheel --no-isolation --outdir /wheels

FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && \
    apt-get install --no-install-recommends --yes git=1:2.47.3-0+deb13u1 ca-certificates=20250419+deb13u1 libzstd1=1.5.7+dfsg-1+deb13u1 openssl=3.5.10-1~deb13u1 libssl3t64=3.5.10-1~deb13u1 openssl-provider-legacy=3.5.10-1~deb13u1 libc6=2.41-12+deb13u6 libc-bin=2.41-12+deb13u6 login.defs=1:4.17.5-0+deb13u1 passwd/trixie-security && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd --system --gid 10001 tw && \
    useradd --system --uid 10001 --gid tw --create-home tw
COPY --from=builder /wheels /wheels
RUN python -m pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels && \
    python -m pip uninstall --yes setuptools wheel jaraco.context && \
    mkdir -p /srv/teamwork/.pi && chown -R tw:tw /srv/teamwork

LABEL org.opencontainers.image.title="Nidvue Teamwork" \
      org.opencontainers.image.description="Full Nidvue Teamwork engine with skill bundle, privacy scanner and git" \
      org.opencontainers.image.license="AGPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/nidvue/teamwork"

USER tw
WORKDIR /srv/teamwork
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=3).status == 200 else 1)" && teamwork health --skip-git-check
CMD ["teamwork", "serve", "--host", "0.0.0.0", "--port", "8765", "--signing-key-env", "TEAMWORK_WEBHOOK_KEY"]
