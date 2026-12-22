# Rspamd Helm Chart

Rspamd spam/malware filtering engine with antivirus (ClamAV), Bayes classifier, and metrics exporter.

## Dependencies

This chart requires:

- Valkey: for learning/caching backend
- Unbound: for DNS queries
- ClamAV: for virus scanning (optional but recommended)

## Installation

Basic installation with all dependencies. Set `global.rspamd.enabled` to the same value as `rspamd.enabled`: Postfix reads it to send mail through Rspamd, and the render fails if the two differ.

```bash
helm upgrade --install opengovmail ./charts/opengovmail \
  --set valkey.enabled=true \
  --set unbound.enabled=true \
  --set rspamd.enabled=true \
  --set global.rspamd.enabled=true \
  --set-string 'rspamd.webui.password=$2$...'   # hash from `rspamadm pw`, see Web UI Access
```

## Configuration

Key values:

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `replicaCount` | int | `1` | Number of replicas |
| `image.repository` | string | `rspamd/rspamd` | Image repository |
| `image.tag` | string | `4.1.1` | Image tag |
| `podSecurityContext` | object | Runs as user 998, with the `RuntimeDefault` seccomp profile | Pod security context, for the Rspamd container and the two dependency checks |
| `persistence.enabled` | bool | `true` | Enable persistent volume for state |
| `persistence.size` | string | `1Gi` | Persistent volume size |
| `dependencies.valkey.host` | string | `opengovmail-valkey` | Valkey service hostname |
| `dependencies.valkey.port` | int | `6379` | Valkey port |
| `dependencies.unbound.host` | string | `opengovmail-unbound` | Unbound DNS hostname |
| `dependencies.unbound.port` | int | `53` | Unbound DNS port |
| `dependencies.clamav.host` | string | `clamav-server` | ClamAV service hostname |
| `dependencies.clamav.port` | int | `3310` | ClamAV port |
| `dependencies.strictInitChecks` | bool | `true` | Fail-fast on dependency unavailability |
| `dependencies.initCheckTimeout` | int | `60` | Init check timeout in seconds |
| `modules.antivirus.enabled` | bool | `true` | Enable antivirus scanning |
| `modules.antivirus.clamav_action` | string | `add_header` | Action on virus: add_header, reject, discard |
| `modules.classifier_bayes.enabled` | bool | `true` | Enable Bayes spam classifier |
| `modules.classifier_bayes.backend` | string | `redis` | Backend for classifier storage. `redis` is Rspamd's name for the Redis protocol, which Valkey speaks |
| `modules.metrics_exporter.enabled` | bool | `true` | Enable Prometheus metrics export |
| `service.milter.port` | int | `11332` | SMTP milter port |
| `service.webui.port` | int | `11334` | Web UI port |
| `service.webui.enabled` | bool | `true` | Enable web UI service |
| `webui.password` | string | `` | Web UI password, ideally a `rspamadm pw` hash. Empty = no password, and the UI answers 401 to every request from outside the pod |

## Override Dependency Hosts

For custom dependency endpoints:

```bash
helm upgrade --install opengovmail ./charts/opengovmail \
  --set rspamd.enabled=true \
  --set global.rspamd.enabled=true \
  --set 'rspamd.dependencies.valkey.host=custom-valkey' \
  --set 'rspamd.dependencies.unbound.host=custom-unbound' \
  --set 'rspamd.dependencies.clamav.host=external-clamav'
```

## Web UI Access

The UI needs `webui.password`. Hash the password with rspamd's own tool and pass the hash:

```bash
kubectl exec -it -n <namespace> statefulset/<release>-rspamd -c rspamd -- rspamadm pw
helm upgrade ... --set-string 'rspamd.webui.password=$2$...'
```

Then port-forward and open `http://localhost:11334/`:

```bash
kubectl port-forward -n <namespace> svc/rspamd 11334:11334
```

## Testing

Run Helm test:

```bash
helm test opengovmail -n mail
```

Verify milter connectivity from postfix:

```bash
kubectl exec -n mail -it <postfix-pod> -- nc -zv opengovmail-rspamd 11332
```

## Init Checks

If `dependencies.strictInitChecks=true`, rspamd will not start until:

- Valkey is reachable on configured host:port
- Unbound DNS is responding on configured host:port

If init checks fail, inspect pod logs:

```bash
kubectl logs -n mail <rspamd-pod> -c check-valkey
kubectl logs -n mail <rspamd-pod> -c check-unbound
```

## Persistence

Rspamd state (learning data, UCL files, ML models) is stored in `/var/lib/rspamd` via `volumeClaimTemplates`. The PVC persists across pod restarts.

## Scaling

v1 supports single replica only (`replicaCount: 1`). Multi-replica support requires shared Valkey + distributed learning (future scope).
