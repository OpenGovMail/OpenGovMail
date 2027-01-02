# OpenDKIM Helm Chart

This chart deploys OpenDKIM for OpenGovMail with configuration rendered from Helm values.

## Features

- Stateful OpenDKIM workload with persistent DKIM keys.
- `opengovmail.yaml` generated from Helm values (`domains`).
- Generated `TrustedHosts`, `SigningTable`, and `KeyTable`.
- Security defaults aligned with compose (`cap_drop: all`, no privilege escalation).

## Install

Installed with the umbrella chart, where it is on by default. See [charts/README.md](../../../README.md) for the install command.

## Required Values

Set at least one domain:

```yaml
domains:
  - domain: example.com
    dkimSelector: mail
    dkimKeySize: 2048
```

## Persistence

- Default path: `/etc/dkimkeys`
- Configure `persistence.storageClass` to your cluster class.
- Use `persistence.existingClaim` if you manage PVC externally.

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `replicaCount` | int | `1` | Number of OpenDKIM pods. Keep it at 1 when `persistence.accessModes` is `ReadWriteOnce`. |
| `image.repository` | string | `ghcr.io/opengovmail/opengovmail-dkim` | Image repository |
| `image.tag` | string | The OpenGovMail release version | Image tag. Each release sets it to the chart's `version`. It's required: the chart's `appVersion` isn't used. |
| `image.pullPolicy` | string | `IfNotPresent` | Image pull policy |
| `nameOverride` | string | `""` | Replaces `opendkim` in the names of the chart's resources |
| `fullnameOverride` | string | `""` | Replaces `<release-name>-opendkim` in the names of the chart's resources |
| `serviceAccount.create` | bool | `true` | Create a ServiceAccount for the pod |
| `serviceAccount.annotations` | object | `{}` | Annotations added to the ServiceAccount |
| `serviceAccount.name` | string | `""` | Name of the ServiceAccount to use. Empty uses the fullname template when `serviceAccount.create` is `true`, or `default` otherwise. |
| `podAnnotations` | object | `{}` | Annotations added to the pod |
| `podLabels` | object | `{}` | Labels added to the pod |
| `podSecurityContext` | object | `fsGroup: 102` | Pod security context. Makes the DKIM keys group-readable by the `opendkim` group. |
| `securityContext` | object | Drops all capabilities, disables privilege escalation, read-only root filesystem | Container security context. OpenDKIM writes keys to `/etc/dkimkeys` and runtime files to `emptyDir` volumes at `/var/run/opendkim` and `/tmp`. |
| `service.enabled` | bool | `true` | Create a Service for OpenDKIM |
| `service.type` | string | `ClusterIP` | Service type |
| `service.port` | int | `8891` | Milter port exposed by the Service |
| `resources` | object | `{}` | CPU and memory requests and limits for the container |
| `nodeSelector` | object | `{}` | Node selector for the pod |
| `tolerations` | list | `[]` | Tolerations for the pod |
| `affinity` | object | `{}` | Affinity rules for the pod |
| `persistence.enabled` | bool | `true` | Enable persistent volume for DKIM keys |
| `persistence.existingClaim` | string | `""` | Use an existing PersistentVolumeClaim instead of creating one |
| `persistence.storageClass` | string | `""` | Storage class of the keys volume. Empty uses the cluster's default. |
| `persistence.accessModes` | list | `["ReadWriteOnce"]` | Access modes for the keys volume |
| `persistence.size` | string | `1Gi` | Size of the keys volume |
| `trustedHosts.defaults` | list | `127.0.0.1`, `localhost`, RFC 1918 ranges | Default hosts and CIDRs allowed to sign mail |
| `trustedHosts.additional` | list | `[]` | Extra hosts or CIDRs added to `TrustedHosts` |
| `domains` | list | `[]` | Domains to sign for. Empty derives one entry from `global.domain`. |
| `opendkimConf` | string | Default `opendkim.conf` (see `values.yaml`) | Configuration mounted as `opendkim.conf` |
| `networkPolicy.enabled` | bool | `false` | Create a NetworkPolicy to restrict ingress to the milter port |
| `networkPolicy.allowedIngressFrom` | list | `[]` | Pod or namespace selectors allowed to connect to OpenDKIM |
| `probes` | object | TCP readiness (10s delay) and liveness (30s delay) probes | Readiness and liveness probe timing settings |

If backups are on, keep OpenDKIM on the same node as Raven. The backup job mounts the volumes of both.

## Notes

- OpenDKIM container entrypoint still generates missing DKIM keys at startup.
- Config changes trigger rolling restart through checksum annotations.
- The container's root filesystem is read-only. OpenDKIM writes keys to `/etc/dkimkeys`, and its PID file and temporary files to `emptyDir` volumes at `/var/run/opendkim` and `/tmp`.

## Local Testing (Step-by-Step)

Use this sequence to test OpenDKIM locally (for example with Minikube).

### 1. Go to project folder

```bash
cd opengovmail
```

### 2. Create namespace (safe to run once)

```bash
kubectl create namespace mail
```

If it already exists, Kubernetes will print `AlreadyExists`. That is fine.

### 3. Deploy OpenDKIM chart

```bash
helm upgrade --install opengovmail ./charts/opengovmail -n mail \
  --set opendkim.enabled=true \
  --set 'opendkim.domains[0].domain=example.test' \
  --set 'opendkim.domains[0].dkimSelector=mail' \
  --set 'opendkim.domains[0].dkimKeySize=2048' \
  --set opendkim.persistence.enabled=true \
  --wait --timeout 5m
```

What this does:

- Installs or upgrades Helm release `opengovmail`.
- Deploys OpenDKIM resources.
- Sets one test domain (`example.test`).
- Waits for resources to become ready.

### 4. Check resources

```bash
kubectl get all -n mail
kubectl get pvc -n mail
```

Expected:

- Pod is `Running`.
- StatefulSet is ready.
- Service exists.
- PVC is `Bound`.

### 5. Check OpenDKIM logs

```bash
kubectl logs -n mail statefulset/opengovmail-opendkim -c opendkim --tail=200
```

You should see startup and key-generation output.

### 6. Run Helm connectivity test

```bash
helm test opengovmail -n mail
```

Expected: test suite succeeds.

### 7. Manual port check from inside cluster

```bash
kubectl run -n mail dkim-probe --rm -it --restart=Never --image=busybox:1.36 -- \
  sh -c "nc -zvw5 opengovmail-opendkim 8891"
```

Expected: port `8891` is open.

### 8. Verify key generation

Get pod name:

```bash
POD=$(kubectl get pod -n mail -l app.kubernetes.io/name=opendkim -o jsonpath='{.items[0].metadata.name}')
echo "$POD"
```

List generated key files:

```bash
kubectl exec -n mail "$POD" -- sh -c "find /etc/dkimkeys -maxdepth 3 -type f | sort"
```

Show generated DNS TXT record file:

```bash
kubectl exec -n mail "$POD" -- sh -c "cat /etc/dkimkeys/example.test/mail.txt"
```

### 9. Test key persistence

Delete pod to force restart:

```bash
kubectl delete pod -n mail "$POD"
```

Wait for StatefulSet to recover:

```bash
kubectl rollout status statefulset/opengovmail-opendkim -n mail --timeout=180s
```

Get new pod name:

```bash
NEWPOD=$(kubectl get pod -n mail -l app.kubernetes.io/name=opendkim -o jsonpath='{.items[0].metadata.name}')
echo "$NEWPOD"
```

Verify keys still exist:

```bash
kubectl exec -n mail "$NEWPOD" -- sh -c "find /etc/dkimkeys -maxdepth 3 -type f | sort"
```

If key files are still present, persistence is working.

### 10. Cleanup (optional)

```bash
helm uninstall opengovmail -n mail
kubectl delete namespace mail
```
