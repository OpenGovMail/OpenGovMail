# Tuwunel Helm Chart

[Tuwunel](https://matrix-construct.github.io/tuwunel/) Matrix homeserver for OpenGovMail chat. Users sign in through ThunderID with their mail account, so `alice@example.com` chats as `@alice:example.com`.

Tuwunel embeds RocksDB, so there is no database to run. It is a single-replica StatefulSet with one volume for the database and uploaded media, and a second one for backups.

## Why first-party templates

The community [`tuwunel-helm`](https://github.com/AreYouLoco/tuwunel-helm) chart was considered. It is not maintained by the Tuwunel team, and the workload is small: a StatefulSet, Service, ConfigMap, Ingress and two PVCs. Owning those templates keeps the image pinned, the config in one reviewed file, and the ThunderID wiring in this repository.

## Installation

Through the umbrella chart, which also registers the client in ThunderID and creates its Secret:

```bash
helm upgrade --install opengovmail ./charts/opengovmail -n mail \
  --set tuwunel.enabled=true
```

This needs:

- A ThunderID: the bundled one, or an external one in `global.thunder.url`. It must serve a publicly trusted certificate.
- `raven.enabled`: its machine-to-machine client registers the Tuwunel application.
- DNS for `matrix.<domain>` and `<domain>` pointing at the cluster (see [DNS](#dns)).

The registration Job (`<release>-tuwunel-oidc-register`) creates an application called "Matrix chat" in ThunderID with client id `TUWUNEL`, and updates it on every upgrade.

Standalone, without the umbrella, create the ThunderID application yourself and a Secret named by `oidc.existingSecret` with the key `clientSecret`. Register this redirect URI:

```text
https://matrix.<domain>/_tuwunel/sso/callback/TUWUNEL
```

## How sign-in works

Password login and registration are off. A Matrix client shows a "ThunderID" button, which sends the user to ThunderID. On first sign-in Tuwunel creates the account, taking the localpart from ThunderID's `username` claim. If that claim is missing, it falls back to the part of `email` before the `@`.

A localpart that is already taken is an error rather than a random ID (`unique_id_fallbacks = false`). The first account to sign in becomes the server admin and joins `#admins:<domain>`.

ThunderID only releases a claim the application lists for userinfo and maps to a requested scope. The registration Job sets both, mapping `username` to the `profile` scope. The user type must define a `username` attribute; ThunderID's built-in `Person` type does.

ThunderID v1.0.2 does not limit sign-in by user type, so any ThunderID user can sign in. `tuwunelDeps.registerJob.allowedUserTypes` decides which attributes ThunderID may release, and the registration Job checks that those types declare `username`. Add the user type of each mail domain's organization unit there.

## DNS

| Record | Points at | Why |
|---|---|---|
| `matrix.<domain>` | the cluster | Client API, and federation when enabled |
| `<domain>` | the cluster | Serves `/.well-known/matrix/client` and `/server`, so clients find the server from an address like `@alice:<domain>` |

If `<domain>` is hosted elsewhere, for example a website, set `wellKnown.enabled=false`. Then serve these two files from that host instead:

```text
https://<domain>/.well-known/matrix/client  {"m.homeserver":{"base_url":"https://matrix.<domain>/"}}
https://<domain>/.well-known/matrix/server  {"m.server":"matrix.<domain>:443"}
```

Federation goes over 443 through that delegation, so port 8448 is not opened.

## Calls

Voice and video calls use Element Call (MatrixRTC). Element X places every call this way, including one-to-one calls. Tuwunel doesn't carry media itself, so without a call backend every call fails with `MISSING_MATRIX_RTC_TRANSPORT`. Turn the backend on with:

```bash
--set tuwunel.matrixRtc.enabled=true
```

This deploys two services next to the homeserver:

| Service | Role |
|---|---|
| LiveKit (`<release>-tuwunel-livekit`) | SFU that relays each participant's audio and video to the others |
| lk-jwt-service (`<release>-tuwunel-rtc-jwt`) | Gives a signed-in user a LiveKit token, after checking their Matrix OpenID token with the homeserver |

Tuwunel advertises them through `livekit_url`, which fills both places clients look: `/_matrix/client/unstable/org.matrix.msc4143/rtc/transports` and the `org.matrix.msc4143.rtc_foci` key in `.well-known/matrix/client`. Only users of this homeserver can start a call (`LIVEKIT_FULL_ACCESS_HOMESERVERS`), and LiveKit opens no rooms on its own (`room.auto_create: false`). The API key and secret are generated on first install and kept in `<release>-tuwunel-rtc`.

It needs:

- **DNS:** `matrix-rtc.<serverName>` (or `matrixRtc.host`) pointing at the cluster. Token requests and LiveKit's signalling WebSocket share this host over 443.
- **Firewall:** media doesn't go through the Ingress. Open these ports on the node:

  | Port | Use |
  |---|---|
  | `7882/udp` | All media, multiplexed on one port |
  | `7881/tcp` | ICE over TCP, for networks that block UDP |

  With UFW: `ufw allow 7882/udp && ufw allow 7881/tcp`. Both ports are bound with `hostPort`, so LiveKit sees the client's real address.
- **A reachable node address:** LiveKit tells clients to send media to the node's IP (`status.hostIP`). On a VPS that is the public address. Check the `INTERNAL-IP` column of `kubectl get nodes -o wide`. If it's private, set `matrixRtc.livekit.nodeIP` to the public address that forwards to the node. On a cloud VM behind 1:1 NAT (AWS, GCP), set `matrixRtc.livekit.useExternalIP=true` instead to discover it over STUN.

lk-jwt-service runs in standalone mode. The application-service mode needs MSC4502 and MSC4512 support in the homeserver, which Tuwunel doesn't have. It checks callers through `/_matrix/federation/v1/openid/userinfo`, which works with federation off.

There's no TURN server. Clients whose network blocks both UDP and port 7881, such as a proxy that allows only 443, can't connect media.

## Configuration

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `serverName` | string | `global.domain` | Matrix server name. **Cannot change after the first start without wiping the database.** |
| `host` | string | `matrix.<serverName>` | Hostname Tuwunel is served on |
| `image.repository` | string | `ghcr.io/matrix-construct/tuwunel` | Image repository |
| `image.tag` | string | chart `appVersion` (`v2.1.1`) | Image tag |
| `imagePullSecrets` | list | `[]` | Secrets for pulling the image from a private registry |
| `nameOverride` | string | `""` | Replaces `tuwunel` in the names of the chart's resources |
| `fullnameOverride` | string | `""` | Replaces `<release-name>-tuwunel` in the names of the chart's resources |
| `federation.enabled` | bool | `false` | Federate with other Matrix servers. Off until the federation policy is decided. |
| `maxRequestSize` | string | `24 MiB` | Largest upload |
| `oidc.enabled` | bool | `true` | Sign in through ThunderID; turns password login off |
| `oidc.clientId` | string | `TUWUNEL` | Client id registered in ThunderID |
| `oidc.existingSecret` | string | `tuwunel-idp` | Secret with the client secret under `clientSecret` |
| `oidc.issuerUrl` | string | `global.thunder.url`, else `https://<domain>:8090` | ThunderID issuer. Must never change. |
| `oidc.useridClaims` | list | `["username", "email"]` | Claims the localpart is taken from |
| `persistence.size` | string | `10Gi` | Database and media volume |
| `backup.enabled` | bool | `true` | Online backups to a second volume |
| `backup.keep` | int | `3` | Backups kept |
| `backup.persistence.size` | string | `5Gi` | Backup volume |
| `backup.trigger.enabled` | bool | `true` | A sidecar that starts a backup when another pod creates `.backup-requested` in the backups volume. The umbrella chart's scheduled backup uses it. |
| `backup.trigger.image.repository`, `backup.trigger.image.tag` | string | `busybox`, `1.37.0` | Image of the sidecar |
| `service.type` | string | `ClusterIP` | Service type |
| `service.port` | int | `8008` | Service port |
| `ingress.enabled` | bool | `true` | Ingress for `host` |
| `ingress.className` | string | `""` | IngressClass; empty uses the cluster default |
| `wellKnown.enabled` | bool | `true` | Ingress for `<serverName>/.well-known/matrix` |
| `matrixRtc.enabled` | bool | `false` | Deploy LiveKit and lk-jwt-service for calls (see [Calls](#calls)) |
| `matrixRtc.host` | string | `matrix-rtc.<serverName>` | Hostname for token requests and LiveKit signalling |
| `matrixRtc.existingSecret` | string | `""` | Secret with `apiKey` and `apiSecret`; empty generates `<release>-tuwunel-rtc` |
| `matrixRtc.livekit.tcpPort` | int | `7881` | ICE over TCP, bound on the node |
| `matrixRtc.livekit.udpPort` | int | `7882` | UDP media, bound on the node |
| `matrixRtc.livekit.nodeIP` | string | node IP | Address advertised to clients for media |
| `matrixRtc.livekit.useExternalIP` | bool | `false` | Discover the public address over STUN instead |
| `matrixRtc.livekit.image.tag` | string | `v1.13.11` | LiveKit image tag |
| `matrixRtc.jwt.image.tag` | string | `0.10.0` | lk-jwt-service image tag |
| `extraEnv` | list | `[]` | Extra `TUWUNEL_*` variables, which override the config file |
| `podAnnotations` | object | `{}` | Annotations added to the pod |
| `podSecurityContext` | object | Runs as user 1000, group 1000, `RuntimeDefault` seccomp profile | Pod security context. The image sets no user and has no shell. |
| `securityContext` | object | Drops all capabilities, disables privilege escalation, read-only root filesystem | Container security context |
| `resources` | object | 100m CPU and 256Mi memory requested, 1 CPU and 1Gi memory limit | Container resources |
| `startupProbe` | object | HTTP GET `/_matrix/client/versions` on `http` | Startup probe (period 10s, failure threshold 180). Allows up to 30 minutes for database migrations on upgrade. |
| `livenessProbe` | object | HTTP GET `/_matrix/client/versions` on `http` | Liveness probe (period 30s, timeout 5s, failure threshold 3) |
| `readinessProbe` | object | HTTP GET `/_matrix/client/versions` on `http` | Readiness probe (period 10s, timeout 5s, failure threshold 3) |
| `terminationGracePeriodSeconds` | int | `120` | Seconds to wait for RocksDB to flush on shutdown |
| `nodeSelector` | object | `{}` | Node selector for the pod |
| `tolerations` | list | `[]` | Tolerations for the pod |
| `affinity` | object | `{}` | Affinity rules for the pod |

Ingress TLS certificates come from cert-manager through `global.tls.issuer`. Traefik passes the `X-Matrix` federation header unchanged and has no request body limit by default. Behind nginx, set `proxy-body-size` to at least `maxRequestSize`.

### Values the OpenGovMail chart sets

The OpenGovMail chart's `values.yaml` changes this default:

| Key | Value | Why |
|-----|-------|-----|
| `tuwunel.wellKnown.certificateFromParent` | `true` | The umbrella chart's `certificate.yaml` already issues `mail.<domain>` and `<domain>`, so cert-manager isn't asked for the Secret again. |

## Testing

```bash
helm test opengovmail -n mail
```

The test checks the client API, the `.well-known` answer and, with OIDC on, that SSO is the offered login. With `matrixRtc` on, it also checks that the call transport is advertised and that lk-jwt-service and LiveKit answer.

To test calls end to end, start a call in Element X between two accounts on different networks, for example one on mobile data. If the call opens but no audio or video arrives, the media ports are closed or the node address is wrong; see [Calls](#calls).

To sign in, open [app.element.io](https://app.element.io), choose to sign in, and change the homeserver to `matrix.<domain>`. Then click the ThunderID button.

## Backups

The Matrix database is backed up with Tuwunel's online backup, to the `backups` volume. With the umbrella chart's `backup.enabled`, a backup runs on its schedule and is copied off the node with the rest of OpenGovMail. To start one yourself, as the server admin, send this in the `#admins:<domain>` room:

```text
!admin server backup-database
!admin server list-backups
!admin server verify-backup
```

Backups hold the database only. Uploaded media lives under `/var/lib/tuwunel/media` on the data volume. The umbrella chart's scheduled backup copies both off the node. Without it, both volumes sit on the same node, so take VolumeSnapshots, or copy them off the node, to survive losing it.

With `backup.trigger.enabled`, any pod on the node that can write to the backups volume as user 1000 can start a backup by creating `.backup-requested` in it. The `backup-trigger` sidecar checks for the file every 5 seconds and sends Tuwunel `SIGUSR2`, which runs `server backup-database`. For that, the pod shares its process namespace, so the sidecar can see Tuwunel's processes. Both run as the same user.

### Restoring

Restore replaces the database with the newest backup. Stop Tuwunel, run it once with `--restore-backup`, then start it again:

```bash
NS=mail; STS=opengovmail-tuwunel
kubectl -n $NS scale statefulset $STS --replicas=0
kubectl -n $NS wait --for=delete pod/$STS-0 --timeout=5m

IMAGE=$(kubectl -n $NS get statefulset $STS -o jsonpath='{.spec.template.spec.containers[0].image}')
kubectl -n $NS apply -f - <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: tuwunel-restore
spec:
  restartPolicy: Never
  securityContext: {runAsUser: 1000, runAsGroup: 1000, runAsNonRoot: true, fsGroup: 1000}
  containers:
    - name: restore
      image: $IMAGE
      args: ["--restore-backup", "--maintenance", "--execute", "server shutdown"]
      env: [{name: TUWUNEL_CONFIG, value: /etc/tuwunel/tuwunel.toml}]
      volumeMounts:
        - {name: config, mountPath: /etc/tuwunel/tuwunel.toml, subPath: tuwunel.toml}
        - {name: oidc, mountPath: /etc/tuwunel/oidc}
        - {name: data, mountPath: /var/lib/tuwunel}
        - {name: backups, mountPath: /var/lib/tuwunel-backups}
  volumes:
    - {name: config, configMap: {name: $STS}}
    - {name: oidc, secret: {secretName: tuwunel-idp, optional: true}}
    - {name: data, persistentVolumeClaim: {claimName: data-$STS-0}}
    - {name: backups, persistentVolumeClaim: {claimName: backups-$STS-0}}
EOF
kubectl -n $NS wait --for=jsonpath='{.status.phase}'=Succeeded pod/tuwunel-restore --timeout=10m
kubectl -n $NS logs tuwunel-restore | grep -i restored   # "Restored database backup"
kubectl -n $NS delete pod tuwunel-restore

kubectl -n $NS scale statefulset $STS --replicas=1
```

Use `--restore-backup=<id>` for a specific backup from `list-backups`. Copy the volume first if you may need to undo the restore.

## Upgrading Tuwunel

Bump `appVersion` in `Chart.yaml`. Database migrations run on start and the listener opens only after they finish, so the startup probe allows 30 minutes. Take a backup first.
