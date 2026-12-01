FROM ghcr.io/astral-sh/uv:0.9.27@sha256:143b40f4ab56a780f43377604702107b5a35f83a4453daf1e4be691358718a6a AS uv

# Build the browser interface. Node is needed only here, so the runtime image stays Python.
FROM node:26.14.0-bookworm-slim@sha256:c54438ba7af5c051f986abcbd084d07111a0c442343f3c27941806a4dddcb57c AS interface
WORKDIR /build
COPY ui/package.json ui/package-lock.json ./ui/
RUN --mount=type=cache,target=/root/.npm npm --prefix ui ci --no-audit --no-fund
# The API types are generated from the contract, which refers to the vendored OpenLineage schema.
COPY contracts/openapi.yaml ./contracts/
COPY src/glineage/schemas/vendor/OpenLineage-2-0-2.json ./src/glineage/schemas/vendor/
COPY ui ./ui
RUN npm --prefix ui run build
FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS builder
COPY --from=uv /uv /bin/uv
WORKDIR /opt/glineage
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --extra server --no-install-project
COPY README.md LICENSE ./
COPY src/glineage ./src/glineage
COPY --from=interface /build/src/glineage/ui ./src/glineage/ui
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --extra server --no-editable

FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
LABEL org.opencontainers.image.title="GLineage" org.opencontainers.image.version="0.1.0rc1" org.opencontainers.image.licenses="Apache-2.0"
ENV PATH="/opt/glineage/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=builder /opt/glineage/.venv /opt/glineage/.venv
RUN install -d -m 0700 -o 10001 -g 10001 /var/lib/glineage && touch /var/lib/glineage/.keep
USER 10001:10001
WORKDIR /opt/glineage
EXPOSE 8000
CMD ["uvicorn", "glineage.api:from_env", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
