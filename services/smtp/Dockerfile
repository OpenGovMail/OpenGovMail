FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive

ARG YQ_VERSION=v4.54.3
ARG YQ_SHA256=129534601871538efe0ba4c5e62a34fb1d5f469bcb975c4fddeb467d82974973

# Fail the build if any command in the checksum verification pipeline fails.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# ======================================
# Install Postfix + SQLite + Tools
# ======================================
# Upgrade first, so the image gets Debian security fixes that the base image
# doesn't include yet. Leave the package versions unpinned to receive security
# updates from the configured Debian repositories during rebuilds.
# hadolint ignore=DL3008
RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        gnupg \
        wget \
        sqlite3 \
        libsqlite3-0 \
        postfix \
        postfix-sqlite && \
    \
    # Ensure SQLite module registered in Postfix
    if ! grep -q "^sqlite" /etc/postfix/dynamicmaps.cf; then \
        echo "sqlite    postfix-sqlite.so    dict_sqlite_open" >> /etc/postfix/dynamicmaps.cf; \
    fi && \
    \
    # Download yq (for YAML parsing in entrypoint)
    wget -nv -O /usr/local/bin/yq "https://github.com/mikefarah/yq/releases/download/${YQ_VERSION}/yq_linux_amd64" && \
    echo "${YQ_SHA256}  /usr/local/bin/yq" | sha256sum -c - && \
    chmod +x /usr/local/bin/yq && \
    \
    # Clean up
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# ======================================
# Prepare app structure
# ======================================
RUN mkdir -p /app/data /etc/postfix/sqlite

# Ensure correct permissions (Postfix needs read-only, not writable)
RUN chmod 755 /etc/postfix && chmod 644 /etc/postfix/* || true

# ======================================
# Copy entrypoint and set permissions
# ======================================
COPY ./smtp/scripts/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# ======================================
# Set work directory
# ======================================
WORKDIR /app


# ======================================
# Entrypoint
# ======================================
CMD ["/entrypoint.sh"]
