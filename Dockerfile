# Version-pinned base: python:3.11-slim (3.11 series, Debian slim).
# No digest is cited: this pin is set here and changed only by a recorded decision.
FROM python:3.11-slim AS builder

WORKDIR /src
COPY . .
RUN python -m pip install --no-cache-dir --upgrade pip build && \
    python -m build --wheel --outdir /wheels

FROM python:3.11-slim

RUN groupadd --system tw && useradd --system --gid tw --create-home tw
COPY --from=builder /wheels /wheels
RUN python -m pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels && \
    mkdir -p /srv/teamwork && chown tw:tw /srv/teamwork

USER tw
WORKDIR /srv/teamwork
EXPOSE 8765
CMD ["teamwork", "serve", "--host", "127.0.0.1", "--port", "8765", "--signing-key-env", "TEAMWORK_WEBHOOK_KEY"]
