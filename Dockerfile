# Replays the gate and rebuilds reports from saved runs. It needs no model.
# To run the agent as well, build with --build-arg EXTRAS="--extra agent --extra judge" and set
# the endpoints in config/models.yaml to a host the container can reach.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /bin/uv
ARG EXTRAS=""
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project ${EXTRAS}
COPY . .
RUN uv sync --locked --no-dev ${EXTRAS} && useradd --create-home app && chown -R app runs
USER app
ENV PATH="/app/.venv/bin:$PATH" EVALGATE_ROOT=/app
ENTRYPOINT ["evalgate"]
CMD ["--help"]
