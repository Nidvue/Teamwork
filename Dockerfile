# P20-W1: multi-arch base pinned by digest. The digest is the OCI index for
# python:3.11-slim, resolved from the registry on 2026-11-30; it covers both
# linux/amd64 and linux/arm64. Update it only by a recorded decision.
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS builder

WORKDIR /src
COPY . .
RUN python -m pip install --no-cache-dir --upgrade pip build && \
    python -m build --wheel --outdir /wheels

FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

RUN apt-get update && \
    apt-get install --no-install-recommends --yes git ca-certificates && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd --system tw && useradd --system --gid tw --create-home tw
COPY --from=builder /wheels /wheels
RUN python -m pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels && \
    mkdir -p /srv/teamwork && chown tw:tw /srv/teamwork

LABEL org.opencontainers.image.title="Nidvue Teamwork" \
      org.opencontainers.image.description="Full Nidvue Teamwork engine with skill bundle, privacy scanner and git" \
      org.opencontainers.image.license="AGPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/nidvue/teamwork"

USER tw
WORKDIR /srv/teamwork
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD teamwork health --skip-git-check
CMD ["teamwork", "serve", "--host", "127.0.0.1", "--port", "8765", "--signing-key-env", "TEAMWORK_WEBHOOK_KEY"]
