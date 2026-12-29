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

## Node placement

These values choose the node that the OpenDKIM pod runs on. They're empty by default, so Kubernetes chooses.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `nodeSelector` | object | `{}` | Node selector for the pod |
| `tolerations` | list | `[]` | Tolerations for the pod |
| `affinity` | object | `{}` | Affinity rules for the pod |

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
