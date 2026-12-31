# Valkey Helm Chart

[Valkey](https://valkey.io/) in-memory data store for rspamd backend storage. Valkey is an open-source fork of Redis and speaks the same protocol.

## Installation

```bash
helm install valkey ./valkey \
  --set persistence.enabled=true \
  --set persistence.size=1Gi
```

## Configuration

Values:

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `replicaCount` | int | `1` | Number of replicas. **Must stay 1**. This chart has no clustering or Sentinel; values > 1 create independent, non-replicated Valkey instances and will corrupt rspamd's shared Bayes/learning data |
| `image.repository` | string | `valkey/valkey` | Image repository |
| `image.tag` | string | `9.1-alpine` | Image tag |
| `image.pullPolicy` | string | `IfNotPresent` | Image pull policy |
| `imagePullSecrets` | list | `[]` | Secrets for pulling the image from a private registry |
| `nameOverride` | string | `""` | Replaces `valkey` in the names of the chart's resources, including the Service, and in the pod labels. Setting it cuts Rspamd off from Valkey, even if you set Rspamd's `dependencies.valkey.host` to the new Service name: Rspamd's NetworkPolicy, on by default, only lets it connect to pods labelled `app.kubernetes.io/name: valkey`. Don't change it on an existing install: Valkey starts with a new, empty volume or the upgrade fails. |
| `fullnameOverride` | string | `""` | Replaces `<release-name>-valkey` in the names of the chart's resources, including the Service. If you set it, set Rspamd's `dependencies.valkey.host` to the same name. Changing it on an existing install starts Valkey with a new, empty volume. |
| `serviceAccount.create` | bool | `true` | Create a ServiceAccount for the pod |
| `serviceAccount.annotations` | object | `{}` | Annotations added to the ServiceAccount |
| `serviceAccount.name` | string | `""` | Name of the ServiceAccount. Empty uses the name of the chart's other resources, or `default` when `serviceAccount.create` is `false`. |
| `podAnnotations` | object | `{}` | Annotations added to the pod |
| `podSecurityContext` | object | Runs as user 999, with the `RuntimeDefault` seccomp profile | Pod security context |
| `securityContext` | object | No privilege escalation, all capabilities dropped, writable root filesystem | Container security context |
| `service.type` | string | `ClusterIP` | Service type. Keep it at `ClusterIP`: Valkey has no password, so don't expose it outside the cluster. |
| `service.port` | int | `6379` | Service port |
| `service.targetPort` | int | `6379` | Container port that the Service sends traffic to. Keep it at `6379`, the port that Valkey listens on. |
| `service.annotations` | object | `{}` | Annotations added to the Service |
| `resources` | object | 100m CPU and 128Mi memory requested, 500m CPU and 512Mi memory limit | Container resources. Valkey keeps its data in memory, so the container is killed if the data outgrows the memory limit. |
| `nodeSelector` | object | `{}` | Node selector for the pod |
| `tolerations` | list | `[]` | Tolerations for the pod |
| `affinity` | object | `{}` | Affinity rules for the pod |
| `persistence.enabled` | bool | `true` | Enable persistent volume |
| `persistence.storageClass` | string | `""` | Storage class of the data volume. Empty uses the cluster's default. |
| `persistence.accessMode` | string | `ReadWriteOnce` | Access mode of the data volume |
| `persistence.size` | string | `1Gi` | Persistent volume size |
| `persistence.mountPath` | string | `/data` | Where the data volume is mounted. Keep it at `/data`, the folder that Valkey saves its data in. |
| `livenessProbe` | object | TCP check of port 6379 | Liveness probe |
| `readinessProbe` | object | TCP check of port 6379 | Readiness probe |
| `networkPolicy.enabled` | bool | `false` | Create a NetworkPolicy that allows connections only on the Valkey port, and only from the pods in `networkPolicy.allowedIngressFrom` |
| `networkPolicy.allowedIngressFrom` | list | `[]` | NetworkPolicy `from` entries for the pods allowed to connect. Empty allows every pod in the same namespace |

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
