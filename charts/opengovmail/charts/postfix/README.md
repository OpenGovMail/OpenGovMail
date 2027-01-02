# Postfix subchart

Runs Postfix, OpenGovMail's mail server for sending and receiving mail. One pod takes mail from other servers on port 25 and from mail apps on port 587, checks it with Rspamd and signs it with OpenDKIM, delivers mail for local users to Raven, and sends the rest to other servers. It uses the `ghcr.io/opengovmail/opengovmail-smtp` image, which `services/smtp/` in this repository builds.

[Overview of the architecture](../../../../docs/concepts/architecture.md) explains how Postfix fits into the platform.

## Turn it on

Postfix is on by default in the OpenGovMail chart (`postfix.enabled: true`). It needs `global.domain`:

```bash
--set global.domain=example.com
```

The [installation guide](../../../../docs/installation-guide.md) gives the full command. The subchart uses templates from the OpenGovMail chart, so you can't install it on its own.

## How it connects

| From | To | Port | What for |
|---|---|---|---|
| Other mail servers | Postfix | 25 | Deliver mail to local users, with optional STARTTLS |
| Mail apps | Postfix | 587 | Send mail, after signing in |
| Pods in the cluster, such as Nextcloud | Postfix | 10025 | Send mail through the in-cluster relay, without signing in |
| Postfix | Raven | 9100 | Socketmap lookups: which domains are local, which users exist, and aliases |
| Postfix | Raven | 12345 | Check the user name and password of a mail app (SASL) |
| Postfix | Raven | 24 | Deliver mail for local users (LMTP) |
| Postfix | Rspamd | 11332 | Check mail for spam (milter), when Rspamd is on |
| Postfix | OpenDKIM | 8891 | Sign mail with DKIM (milter) |
| Postfix | Other mail servers | 25 | Send mail to users of other domains |

Postfix finds Raven, Rspamd and OpenDKIM by their Service names in `global.serviceNames`. If a milter can't be reached, Postfix accepts the message without it (`milter_default_action = accept`).

The subchart creates two Services:

- `postfix` (`global.serviceNames.postfix`), for ports 25 and 587. The name doesn't depend on the release name.
- `postfix-relay`, a ClusterIP Service for port 10025. It's separate, so that exposing the `postfix` Service never exposes the relay.

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `image.repository` | string | `ghcr.io/opengovmail/opengovmail-smtp` | Image repository |
| `image.tag` | string | The OpenGovMail release version | Image tag. Each release sets it to the chart's `version`. It's required: the chart's `appVersion` isn't used. |
| `image.pullPolicy` | string | `IfNotPresent` | Image pull policy |
| `nameOverride` | string | `""` | Replaces `postfix` in the names of the Deployment and ConfigMap |
| `fullnameOverride` | string | `""` | Replaces `<release-name>-postfix` in the names of the Deployment and ConfigMap. The Service names don't change. |
| `service.type` | string | `ClusterIP` | Type of the `postfix` Service. Mail from outside arrives through `hostPort`, so the Service is for the cluster and `helm test`. Set `LoadBalancer` or `NodePort` to expose Postfix through the Service instead. |
| `service.externalTrafficPolicy` | string | `Local` | External traffic policy of the `postfix` Service, used only when `service.type` isn't `ClusterIP`. It must be `Local`, or the render fails: with `Cluster`, mail from outside arrives from cluster IP addresses, and OpenDKIM signs mail from those. |
| `service.ports.smtp` | int | `25` | SMTP port of the Service, and the node port when `hostPort.enabled` is on. Postfix listens on 25 in the container. |
| `service.ports.submission` | int | `587` | Submission port of the Service, and the node port when `hostPort.enabled` is on. Postfix listens on 587 in the container. |
| `hostPort.enabled` | bool | `true` | Bind ports 25 and 587 on the node, so Postfix sees the real IP addresses of the servers and apps that connect, which spam checks need. Only one Postfix pod can run on each node, so the Deployment uses the `Recreate` strategy. |
| `probes.enabled` | bool | `true` | Add startup, readiness and liveness probes that open a TCP connection to port 25 |
| `resources` | object | `{}` | CPU and memory requests and limits of the container |
| `podAnnotations` | object | `{}` | Annotations added to the pod |
| `nodeSelector` | object | `{}` | Node selector for the pod. On a cluster with more than one node, use it to keep Postfix on the node that has the public IP address and the matching DNS records. |
| `tolerations` | list | `[]` | Tolerations for the pod |
| `affinity` | object | `{}` | Affinity rules for the pod |
| `podSecurityContext` | object | `RuntimeDefault` seccomp profile | Pod security context |
| `securityContext` | object | Runs as root with only the capabilities Postfix needs, read-only root filesystem | Container security context. Postfix must start as root. It then runs its processes as the `postfix` user, most of them in a chroot. `values.yaml` lists what each capability is for. |

### Global values it reads

| Key | What for |
|-----|----------|
| `global.domain` | Required. The mail domain, `mydomain` in `main.cf`. |
| `global.mailHostname` | The name Postfix uses for itself (`myhostname`). Empty uses `mail.<domain>`. |
| `global.tls.enabled` | Turn on TLS for ports 25 and 587 with the certificate Secret below. |
| `global.tlsSecretName` | The certificate Secret mounted at `/certs`. Empty uses the cert-manager Secret of `global.mailHostname`. |
| `global.sasl.enabled` | Check the passwords of mail apps against Raven. |
| `global.serviceNames` | The Service names of Raven, Rspamd and OpenDKIM, and of Postfix itself. |
| `global.imagePullSecrets` | Secrets for pulling the image from a private registry |

## TLS and sign-in

With `global.tls.enabled` on:

- Port 25 offers STARTTLS but doesn't require it, because some servers can't use TLS.
- Port 587 requires TLS, and accepts a user name and password only over TLS.
- Both accept only TLS 1.2 and later, with strong ciphers.

Whatever `global.tls.enabled` is, Postfix uses TLS to other servers when they offer it.

With `global.sasl.enabled` on, Postfix checks the user names and passwords of mail apps against Raven. Port 587 sends mail only for apps that signed in.

The relay on port 10025 has no TLS and no sign-in, and sends mail for any pod in the cluster. If the cluster runs workloads you don't trust, limit which pods can reach it with a NetworkPolicy.

## Limits

These limits are set in `files/postfix/main.cf`. They aren't values.

| Setting | Limit |
|---|---|
| `smtpd_client_connection_count_limit` | 20 connections at once from one client |
| `smtpd_client_connection_rate_limit` | 10 connections a minute from one client |
| `smtpd_client_message_rate_limit` | 100 messages a minute from one client |
| `smtpd_client_recipient_rate_limit` | 200 recipients a minute from one client |
| `smtpd_recipient_limit` | 50 recipients in one message |

## Configuration and storage

The chart renders `main.cf`, `master.cf` and `opengovmail.yaml` from `files/postfix/` and the values above, into the `<release-name>-postfix` ConfigMap. A change to them restarts the pod.

The container's root filesystem is read-only. The mail queue (`/var/spool/postfix`), Postfix's data (`/var/lib/postfix`), its log (`/var/log/mail.log`) and `/tmp` are `emptyDir` volumes. They last as long as the pod, so mail waiting in the queue is lost when the pod is deleted.

## Test

`helm test` runs a pod that checks that the SMTP and submission ports of the Postfix Service accept connections.

```bash
helm test opengovmail -n opengovmail
```
