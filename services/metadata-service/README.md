# OpenGovMail Metadata Service

A Go service that sends ClamAV signature heartbeat data to the Super Platform.

## What It Does

- Monitors ClamAV signature database (`daily.cvd/cld`)
- Automatically detects server IP address
- Sends heartbeat data every 60 seconds (configurable)
- Receives results from Super Platform

## Quick Start

### 1. Configure

Edit `.env` file:

```bash
EXTERNAL_API_URL=https://your-super-platform.com/v1/opengovmail/events
API_KEY=your-secret-api-key-here
PUSH_INTERVAL_SECONDS=60
```

### 2. Deploy

The Helm chart doesn't include this service yet. Run the image next to a ClamAV signature database:

```bash
docker run -d --name opengovmail-metadata --env-file .env -p 8888:8888 \
  -v /var/lib/clamav:/var/lib/clamav:ro \
  ghcr.io/opengovmail/opengovmail-metadata-service:main
```

### 3. Check Logs

```bash
docker logs -f opengovmail-metadata
```

You should see:

```text
Instance ID: 192.168.1.100
Sending heartbeat: {"timestamp":"2026-03-05T10:30:00Z","instance_id":"192.168.1.100"...}
Successfully pushed heartbeat to Super Platform (status: 200)
```

## Heartbeat Payload

The service sends this JSON every 60 seconds:

```json
{
  "timestamp": "2026-03-05T10:31:00Z",
  "instance_id": "192.168.1.100",
  "signature_version": "daily.cvd:27930",
  "signature_updated_at": "2026-03-04T08:55:00Z"
}
```

**Fields:**

- `timestamp` - Current time (UTC)
- `instance_id` - Server IP address (auto-detected)
- `signature_version` - ClamAV database version
- `signature_updated_at` - When signature was last updated

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `EXTERNAL_API_URL` | Yes | - | Super Platform endpoint URL |
| `API_KEY` | Yes* | - | API key for authentication |
| `PUSH_INTERVAL_SECONDS` | No | 60 | Heartbeat frequency in seconds. Must be a positive integer when `ENABLE_PUSH_SERVICE` is enabled; `0` or negative values make the service exit at startup with an error. |
| `ENABLE_PUSH_SERVICE` | No | true | Enable/disable heartbeat. Accepts `1`, `t`, `T`, `TRUE`, `true`, `True` to enable and `0`, `f`, `F`, `FALSE`, `false`, `False` to disable. Invalid values log a warning and use the default (`true`). |
| `PORT` | No | 8888 | Service port |
| `CLAMAV_DB_PATH` | No | /var/lib/clamav | ClamAV database location |

*Required for receiving results from Super Platform. When `API_KEY` is not set, the service still runs and sends heartbeats, but `POST /api/results` rejects every request with `503 Service Unavailable`.

## API Endpoints

### GET /health

Health check (no authentication required)

```bash
curl http://localhost:8888/health
```

Response:

```json
{
  "status": "healthy",
  "timestamp": "2026-03-05T10:30:00Z"
}
```

### POST /api/results

Receive results from Super Platform (requires API key)

| Response | When |
|---|---|
| `200 OK` | The `X-API-Key` header matches `API_KEY` |
| `401 Unauthorized` | The `X-API-Key` header is missing or wrong |
| `503 Service Unavailable` | `API_KEY` isn't set on the server |

The service is meant to be called server to server. It sends no CORS headers, so web pages on other sites can't call it from a browser.

```bash
curl -X POST http://localhost:8888/api/results \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-secret-api-key-here" \
  -d '{
    "status": "success",
    "timestamp": "2026-03-05T10:30:00Z",
    "data": {}
  }'
```

## Build & Run

### Using Docker

```bash
docker build -t opengovmail-metadata-service .
```

### Using Makefile

```bash
make build    # Build binary
make run      # Run locally
make clean    # Clean up
```

### Manual Build

```bash
go build -o metadata-service main.go
./metadata-service
```

## Troubleshooting

**No heartbeats being sent?**

1. Check `EXTERNAL_API_URL` is set correctly
2. Verify `ENABLE_PUSH_SERVICE=true`
3. Check logs: `docker logs opengovmail-metadata`

**Instance ID showing "unknown"?**

- Network connectivity issue
- Check logs for "Warning: could not determine server IP"

**ClamAV signature version is 0?**

1. Verify `/var/lib/clamav/daily.cvd` exists
2. Check ClamAV container is running
3. Wait for ClamAV to download signatures

**Authentication errors?**

- `503` means `API_KEY` isn't set on the server. Set it and restart the service.
- `401` means the key is missing or wrong. Verify `API_KEY` matches between client and server.
- Include `X-API-Key` header in requests
