FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
EXPOSE 8891

# non root opendkim user
RUN groupadd -r opendkim && useradd -r -g opendkim -s /usr/sbin/nologin opendkim

# Upgrade first, so the image gets Debian security fixes that the base image
# doesn't include yet. Leave the package versions unpinned to receive security 
# updates from the configured Debian repositories during rebuilds.
# hadolint ignore=DL3008
RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends \
    opendkim \
    opendkim-tools \
    openssl \
    ca-certificates \
    curl && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

# Install yq for YAML parsing
ARG YQ_VERSION=v4.54.3
ARG YQ_SHA256=129534601871538efe0ba4c5e62a34fb1d5f469bcb975c4fddeb467d82974973

# Fail the build if any command in the checksum verification pipeline fails.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN curl -fL -o /usr/local/bin/yq "https://github.com/mikefarah/yq/releases/download/${YQ_VERSION}/yq_linux_amd64" && \
    echo "${YQ_SHA256}  /usr/local/bin/yq" | sha256sum -c - && \
    chmod +x /usr/local/bin/yq

# Create directories with proper ownership and permissions
RUN mkdir -p /etc/opendkim  /var/run/opendkim

COPY ./dkim/scripts/entrypoint.sh /entrypoint.sh

# IMPORTANT: Fix ownership of ALL files after copying
RUN chown -R opendkim:opendkim /etc/opendkim /var/run/opendkim /entrypoint.sh && \
    chmod 750 /entrypoint.sh

# Use the service account created above to preserve OpenDKIM file ownership
# hadolint ignore=DL3066
USER opendkim
ENTRYPOINT ["/entrypoint.sh"]