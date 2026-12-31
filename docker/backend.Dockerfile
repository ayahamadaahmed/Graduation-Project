# The MedMind Backend with the Clinical Notes agent inside it, and the MCP server (same code, other command).
FROM python:3.11.15-slim-bookworm AS odbc
# Microsoft's ODBC Driver 18 for SQL Server, from Microsoft's own Debian 12 repository
RUN set -eux; \
    apt-get update; apt-get install -y --no-install-recommends ca-certificates curl gnupg; \
    curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg; \
    echo "deb [arch=amd64,arm64 signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" > /etc/apt/sources.list.d/mssql-release.list; \
    apt-get update; ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18; \
    apt-get purge -y curl gnupg; apt-get autoremove -y; rm -rf /var/lib/apt/lists/*

FROM odbc
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/srv/medmind:/srv/medmind/agent HOME=/tmp
WORKDIR /srv/medmind
COPY docker/requirements.txt docker/constraints.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt -c /tmp/constraints.txt

# what runs, and nothing else (backend.Dockerfile.dockerignore keeps out .env, tests, migrations, backups and data)
COPY app app
COPY mcp_server mcp_server
COPY ["Clinical Notes", "Clinical Notes"]
COPY agent agent
RUN mkdir -p data/diagnostics data/mail_outbox && chown -R 10001 data
USER 10001
