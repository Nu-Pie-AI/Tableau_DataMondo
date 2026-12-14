# Tableau Builder backend (contract v1). Build with the agent kit as a named context:
#
#   docker build --build-context agent-kit=../../datamondo-agent-kit/python -t agent-tableau-builder-api .
#
# Runs on Cloud Run: it listens on $PORT (default 8080). `migrate` as the command runs the database
# migrations for the agent schema instead (used by the deploy recipe before each release).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080 \
    APP_ENV=production \
    STORAGE_DIR=/srv/data \
    TMPDIR=/tmp

WORKDIR /srv
RUN groupadd --system --gid 10001 agent \
    && useradd --system --uid 10001 --gid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin agent

# Pinned third-party packages first (cached between builds), then the kit, then the app.
COPY requirements.lock /tmp/requirements.lock
RUN pip install -r /tmp/requirements.lock
COPY --from=agent-kit . /tmp/agent-kit
RUN pip install --no-deps "/tmp/agent-kit[db]" && rm -rf /tmp/agent-kit

COPY --chown=10001:10001 alembic.ini /srv/alembic.ini
COPY --chown=10001:10001 migrations /srv/migrations
COPY --chown=10001:10001 app /srv/app
COPY --chown=10001:10001 docker-entrypoint.sh /srv/docker-entrypoint.sh
RUN chmod 0555 /srv/docker-entrypoint.sh \
    && mkdir -p /srv/data && chown 10001:10001 /srv/data

# Uploads, their Parquet copies and built workbooks live under $STORAGE_DIR. On Cloud Run, mount
# the agent's data bucket there (Cloud Storage volume); without it files last only as long as the
# instance.

USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["/srv/docker-entrypoint.sh"]
CMD ["serve"]
