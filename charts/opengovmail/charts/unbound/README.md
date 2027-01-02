# Unbound subchart

Runs Unbound, a recursive DNS resolver, for Rspamd's DNS and blocklist (RBL) lookups. It resolves from the root servers itself, because Spamhaus, SURBL and other blocklists refuse queries that arrive through public resolvers.

## Turn it on

Unbound is off by default. Turn it on together with Rspamd and Valkey in your values file. Rspamd waits for Valkey at startup and doesn't start without it.

```yaml
rspamd:
  enabled: true
unbound:
  enabled: true
valkey:
  enabled: true
```

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `replicaCount` | int | `1` | Number of Unbound pods |
| `image.repository` | string | `klutchell/unbound` | Image repository. A distroless image that runs as the `unbound` user. |
| `image.tag` | string | `1.26.2` | Image tag |
| `image.pullPolicy` | string | `IfNotPresent` | Image pull policy |
| `imagePullSecrets` | list | `[]` | Secrets for pulling the image from a private registry |
| `nameOverride` | string | `""` | Replaces `unbound` in the names of the chart's resources |
| `fullnameOverride` | string | `""` | Replaces `<release-name>-unbound` in the names of the chart's resources |
| `serviceAccount.create` | bool | `true` | Create a ServiceAccount for the pod |
| `serviceAccount.annotations` | object | `{}` | Annotations added to the ServiceAccount |
| `serviceAccount.name` | string | `""` | Name of the ServiceAccount to use. Empty uses the fullname template when `serviceAccount.create` is `true`, or `default` otherwise. |
| `podAnnotations` | object | `{}` | Annotations added to the pod |
| `podSecurityContext` | object | Runs as user 101, group 102, `RuntimeDefault` seccomp profile, `net.ipv4.ip_unprivileged_port_start=53` sysctl | Pod security context. See [Security](#security). |
| `securityContext` | object | Drops all capabilities, disables privilege escalation, writable root filesystem | Container security context. The root filesystem stays writable so Unbound can update `/var/unbound/root.key`. See [Security](#security). |
| `service.port` | int | `53` | Service port |
| `resources.limits.memory` | string | `256Mi` | Memory limit. Lower it only together with the cache sizes in `configuration`. |
| `nodeSelector` | object | `{}` | Node selector for the pod |
| `tolerations` | list | `[]` | Tolerations for the pod |
| `affinity` | object | `{}` | Affinity rules for the pod |
| `persistence` | object | Disabled (`enabled: false`, `512Mi`, `/var/lib/unbound`) | Persistent volume settings. Unbound keeps its cache in memory; see [Persistence](#persistence). |
| `configuration` | string | Recursive `unbound.conf` (see `values.yaml`) | Required. Mounted over the image's `unbound.conf`. The default resolves recursively, validates DNSSEC, runs without chroot or a user switch, and sizes its caches for a 256Mi limit. |
| `livenessProbe` | object | TCP check of port 53 | Liveness probe (initial delay 60s, period 30s, timeout 5s, failure threshold 3) |
| `readinessProbe` | object | TCP check of port 53 | Readiness probe (initial delay 30s, period 10s, timeout 5s, failure threshold 3) |
| `networkPolicy.enabled` | bool | `false` | Create a NetworkPolicy to restrict ingress to port 53. See [Network policy](#network-policy). |
| `networkPolicy.allowedIngressFrom` | list | `[]` | Pod or namespace selectors allowed to query Unbound. Empty allows every pod in the same namespace. |

## Security

Unbound runs as the image's `unbound` user (UID 101, GID 102) from the start, with every Linux capability dropped, privilege escalation off and the `RuntimeDefault` seccomp profile.

- To let a non-root user listen on port 53, the pod sets the sysctl `net.ipv4.ip_unprivileged_port_start=53`. Kubernetes treats it as a safe sysctl since version 1.22, so the node needs no extra setting.
- `/var/unbound` belongs to the `unbound` user. It holds the root hints and the DNSSEC trust anchor, which Unbound rewrites when the root key rolls over.

## Network policy

Unbound accepts DNS queries on port 53 over UDP and TCP from any pod in the cluster. Set `unbound.networkPolicy.enabled: true` in your values file to limit who can connect. In OpenGovMail, Rspamd is Unbound's only client, so allow only its pods:

```yaml
unbound:
  networkPolicy:
    enabled: true
    allowedIngressFrom:
      - podSelector:
          matchLabels:
            app.kubernetes.io/name: rspamd
```

The policy takes effect only if your cluster's network plugin (its CNI) enforces NetworkPolicy. With the default, `unbound.networkPolicy.enabled: false`, nothing changes for existing installs. Empty `allowedIngressFrom` allows every pod in the same namespace. The policy also always admits the chart's `helm test` pod, so the test can reach Unbound with the policy on.

## Test it

Run the Helm test after installing the chart:

```bash
helm test <release-name> -n <namespace> --logs
```

The test uses a BusyBox pod to resolve `example.com` through the Unbound
Service on its configured port. The test fails if the DNS lookup fails.

To check DNS resolution and blocklist lookups manually, run these commands from a pod in the namespace that has `dig` installed. If you set a custom `allowedIngressFrom`, such as only Rspamd pods, that pod must match one of its entries, or the NetworkPolicy blocks it:

```bash
# A normal lookup
dig @<release-name>-unbound example.com

# Spamhaus's test entry: answers 127.0.0.2 when blocklist lookups work
dig @<release-name>-unbound 2.0.0.127.zen.spamhaus.org +short
```

## Persistence

The StatefulSet mounts a volume at `/var/lib/unbound`. Unbound keeps its cache in memory and doesn't use that volume. It stays because Kubernetes doesn't allow a StatefulSet's volume claims to change in place, so removing it would break upgrades.
