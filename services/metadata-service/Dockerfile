# Build stage
FROM golang:1.27-alpine3.24 AS builder

WORKDIR /app

# Install Git from the configured Alpine repositories so rebuilds receive
# available updates to the build tooling.
# hadolint ignore=DL3018
RUN apk add --no-cache git

# Copy go mod files
COPY go.mod go.sum ./

# Download dependencies
RUN go mod download

# Copy source code
COPY main.go ./

# Build the binary
RUN CGO_ENABLED=0 GOOS=linux go build -a -installsuffix cgo -o metadata-service .

# Runtime stage
FROM alpine:3.25

# Upgrade the base image's packages first, so each build, including the weekly
# rebuild, gets the Alpine security fixes released since the base image was made.
# Leave ca-certificates unpinned to receive available certificate updates.
# hadolint ignore=DL3018
RUN apk upgrade --no-cache && \
    apk add --no-cache ca-certificates

# Create a non-root user and group
RUN addgroup -S appgroup && adduser -S appuser -G appgroup

WORKDIR /app

# Copy the binary from builder and set ownership
COPY --from=builder --chown=appuser:appgroup /app/metadata-service .

# Use the non-root user created above to preserve the existing UID mapping.
# hadolint ignore=DL3066
USER appuser

# Expose metadata API port
EXPOSE 8888

# Run the service
CMD ["./metadata-service"]
