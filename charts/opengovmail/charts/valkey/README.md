# Valkey Helm Chart

[Valkey](https://valkey.io/) in-memory data store for rspamd backend storage. Valkey is an open-source fork of Redis and speaks the same protocol.

## Installation

```bash
helm install valkey ./valkey \
  --set persistence.enabled=true \
  --set persistence.size=1Gi
```

## Configuration

Key values:

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `replicaCount` | int | `1` | Number of replicas. **Must stay 1**. This chart has no clustering or Sentinel; values > 1 create independent, non-replicated Valkey instances and will corrupt rspamd's shared Bayes/learning data |
| `image.repository` | string | `valkey/valkey` | Image repository |
| `image.tag` | string | `9.1-alpine` | Image tag |
| `persistence.enabled` | bool | `true` | Enable persistent volume |
| `persistence.size` | string | `1Gi` | Persistent volume size |
| `service.port` | int | `6379` | Service port |
| `networkPolicy.enabled` | bool | `false` | Create a NetworkPolicy that allows connections only on the Valkey port, and only from the pods in `networkPolicy.allowedIngressFrom` |
| `networkPolicy.allowedIngressFrom` | list | `[]` | NetworkPolicy `from` entries for the pods allowed to connect. Empty allows every pod in the same namespace |
| `podSecurityContext` | object | Runs as user 999, with the `RuntimeDefault` seccomp profile | Pod security context |

## Usage

Access Valkey within the cluster:

```bash
valkey-cli -h <release-name>-valkey -p 6379
```

For port-forward:

```bash
kubectl port-forward svc/<release-name>-valkey 6379:6379
valkey-cli -h localhost -p 6379
```

## Persistence

Valkey data is stored in `/data` via `volumeClaimTemplates`. The PVC persists across pod restarts.

## Network policy

Valkey has no password, so any pod that can reach port 6379 can read and change Rspamd's data. Set `networkPolicy.enabled: true` to limit who can connect. In OpenGovMail, Rspamd is Valkey's only client, so allow only its pods:

```yaml
networkPolicy:
  enabled: true
  allowedIngressFrom:
    - podSelector:
        matchLabels:
          app.kubernetes.io/name: rspamd
```

The policy takes effect only if your cluster's network plugin enforces NetworkPolicy. It also always admits the chart's `helm test` pod, so the test passes with the policy on.

## Test

`helm test` runs a pod that sends `PING` to Valkey with `valkey-cli`, using the chart's Valkey image. The test fails if Valkey doesn't reply `PONG`.

```bash
helm test opengovmail -n mail
```

## Dependencies

The Valkey chart has no external dependencies.
