# Raven subchart

Runs Raven, OpenGovMail's mail store. One pod serves mailboxes to mail apps over IMAP, takes delivered mail from Postfix over LMTP, checks passwords for Postfix (SASL), and answers Postfix's lookups of domains, users and aliases (socketmap). Raven keeps each user's mailbox in its own SQLite database and stores attachments in SeaweedFS.

Raven's source code is in the [OpenGovMail/raven](https://github.com/OpenGovMail/raven) repository. [Overview of the architecture](../../../../docs/concepts/architecture.md) explains how Raven fits into the platform.

## Turn it on

Raven is on by default in the OpenGovMail chart (`raven.enabled: true`). It needs `global.domain`, and a first install also needs the two secrets Raven uses to sign in to ThunderID:

```bash
--set global.domain=example.com \
--set global.ravenIdp.clientSecret=$(openssl rand -hex 32) \
--set global.ravenIdp.directAuthSecret=$(openssl rand -hex 32)
```

The [installation guide](../../../../docs/installation-guide.md) gives the full command. [Helm values](../../../../docs/reference/helm-values.md) lists the Raven values that you're most likely to change.

## How it connects

| From | To | Port | What for |
|---|---|---|---|
| Mail apps | Raven | 143, 993 | Read mail over IMAP, with STARTTLS on 143 and TLS on 993 |
| Postfix | Raven | 9100 | Socketmap lookups: which domains are local, which users exist, and aliases |
| Postfix | Raven | 12345 | Check the user name and password of mail that a mail app submits (SASL) |
| Postfix | Raven | 24 | Deliver incoming mail (LMTP) |
| Raven | ThunderID | 8090 by default | Check passwords, validate OAuth tokens, and read users, groups and organization units |
| Raven | SeaweedFS | 8333 | Store and read attachments over the S3 API |

Postfix finds Raven by its Service name, `raven`, which `global.serviceNames.raven` sets. The name doesn't depend on the release name, so the Postfix configuration can refer to it.

Raven reaches ThunderID on its public name, `global.domain` by default, not on its in-cluster Service name. ThunderID's certificate covers only the public name, and Raven always verifies TLS. On a single-node k3s install, the connection goes out to the node's IP address and back in.

## Values

The defaults are the subchart's own. [Values the OpenGovMail chart sets](#values-the-opengovmail-chart-sets) lists the ones that the OpenGovMail chart changes.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `replicaCount` | int | `1` | Number of pods. **Keep it at 1.** Raven is the only writer to its ReadWriteOnce data volume, and the Deployment uses the `Recreate` strategy so that two pods never run at once. |
| `image.repository` | string | `ghcr.io/opengovmail/raven` | Image repository |
| `image.tag` | string | `v0.9.1` | Image tag. Raven v0.9.1 and later need `organizationUnitDomains`. Empty uses the chart's `appVersion`, `latest`. |
| `image.pullPolicy` | string | `IfNotPresent` | Image pull policy |
| `imagePullSecrets` | list | `[]` | Secrets for pulling the image from a private registry |
| `nameOverride` | string | `""` | Replaces `raven` in the names of the chart's resources |
| `fullnameOverride` | string | `""` | Replaces `<release-name>-raven` in the names of the chart's resources. The Service name doesn't change. |
| `podAnnotations` | object | `{}` | Annotations added to the pod |
| `podSecurityContext` | object | `RuntimeDefault` seccomp profile | Pod security context |
| `securityContext` | object | Runs as root, read-only root filesystem | Container security context. Raven binds ports below 1024 and manages its data folder as root. |
| `service.type` | string | `ClusterIP` | Service type |
| `service.annotations` | object | `{}` | Annotations added to the Service |
| `hostPort.enabled` | bool | `false` | Bind ports 143 and 993 on the node, so mail apps reach Raven on the node's IP address. Only one Raven pod can run on each node. |
| `ports.imap` | int | `143` | IMAP port, with STARTTLS |
| `ports.imaps` | int | `993` | IMAP over TLS port |
| `ports.lmtp` | int | `24` | LMTP port that Postfix delivers mail to |
| `ports.sasl` | int | `12345` | SASL port that Postfix checks passwords on |
| `ports.socketmap` | int | `9100` | Socketmap port that Postfix looks up domains, users and aliases on |
| `persistence.storageClass` | string | `""` | Storage class of the data volume. Empty uses the cluster's default. |
| `persistence.accessMode` | string | `ReadWriteOnce` | Access mode of the data volume |
| `persistence.size` | string | `5Gi` | Size of the data volume, which holds the mailbox databases |
| `persistence.mountPath` | string | `/app/data` | Where the data volume is mounted. The databases are in its `databases` folder. |
| `tls.enabled` | bool | `true` | Mount a certificate for IMAP over TLS and STARTTLS |
| `tls.existingSecret` | string | `""` | Secret that holds the certificate. Empty uses the cert-manager certificate of `global.mailHostname` (or the Secret in `global.tlsSecretName`) when `global.tls.enabled` is on and `global.domain` is set, and otherwise a self-signed certificate that the chart creates and keeps across upgrades. |
| `tls.certManagerKeys` | bool | `false` | Set to `true` when the Secret has cert-manager's `tls.crt` and `tls.key` keys. The chart then mounts them as the `fullchain.pem` and `privkey.pem` files that Raven reads. |
| `tls.mountPath` | string | `/certs` | Where the certificate is mounted |
| `thunder.host` | string | `""` | ThunderID host that checks passwords. Empty uses the host of `global.thunder.url`, or else `global.domain`. |
| `thunder.port` | int | `8090` | ThunderID port that checks passwords. Used only when `thunder.host` is set or `global.thunder.url` is empty. Otherwise Raven uses the port of `global.thunder.url`, or 443 when the URL has none. |
| `thunder.publicHost` | string | `""` | ThunderID host in OAuth tokens, which Raven checks the tokens' issuer against. Empty uses the host of `global.thunder.url`, or else `global.domain`. |
| `thunder.publicPort` | int | `8090` | ThunderID port in OAuth tokens. Used only when `thunder.publicHost` is set or `global.thunder.url` is empty. Otherwise Raven uses the port of `global.thunder.url`, or 443 when the URL has none. |
| `thunder.audience` | string | `EMAIL_APP` | Audience that OAuth tokens must have |
| `thunder.idpSecretName` | string | `""` | Secret with the `clientSecret` and `directAuthSecret` keys, which Raven uses to sign in to ThunderID. Set both secrets at install time with `global.ravenIdp.clientSecret` and `global.ravenIdp.directAuthSecret`. Empty starts Raven without them, and sign-in fails. |
| `thunder.idpClientId` | string | `RAVEN_SYSTEM` | ThunderID application that Raven signs in as. `global.ravenIdp.clientId` takes precedence. |
| `thunder.resourceIdentifier` | string | `""` | Resource server that Raven asks ThunderID for a token to. Empty lets Raven derive it from the ThunderID address it uses, plus `/mcp`. |
| `organizationUnitDomains` | object | `{}` | Mail domains each ThunderID organization unit owns, keyed by its ID, main domain first. A domain belongs to only one organization unit. An organization unit that isn't listed owns no domain, so its mail is rejected and its users can't sign in. Empty gives `global.domain` to the bundled ThunderID's default organization unit. Required with an external ThunderID. |
| `blobStorage.enabled` | bool | `true` | Store attachments in S3-compatible storage |
| `blobStorage.endpoint` | string | `""` | S3 endpoint. Empty uses the bundled SeaweedFS at `http://<global.serviceNames.s3>:8333`. |
| `blobStorage.region` | string | `us-east-1` | S3 region |
| `blobStorage.bucket` | string | `email-attachments` | S3 bucket for attachments |
| `blobStorage.accessKey` | string | `raven` | S3 access key, used when `global.s3.accessKey` is empty |
| `blobStorage.secretKey` | string | `""` | S3 secret key, used when `global.s3.secretKey` is empty. Empty derives a key from the release name, the same way SeaweedFS does. Set your own in `global.s3.secretKey` at install time in production. |
| `delivery.defaultFolder` | string | `INBOX` | Folder that delivered mail goes to |
| `delivery.quotaEnabled` | bool | `false` | Refuse delivery to a mailbox that is over `delivery.quotaLimit` |
| `delivery.quotaLimit` | int | `1073741824` | Mailbox size limit in bytes, 1 GiB by default |
| `delivery.rejectUnknownUser` | bool | `false` | Sets `reject_unknown_user` in Raven's delivery settings. Raven v0.9.1 reads it but doesn't act on it. Postfix already rejects mail for unknown users through the socketmap lookup. |
| `delivery.logLevel` | string | `info` | Log level of mail delivery |
| `env.cacheTtlSeconds` | int | `300` | How long the socketmap service caches the users and aliases it looked up in ThunderID, in seconds |
| `env.tokenRefreshSeconds` | int | `3300` | How often the socketmap service renews its ThunderID token, in seconds |
| `resources` | object | 50m CPU and 128Mi memory requested, 500m CPU and 512Mi memory limit | Container resources |
| `livenessProbe` | object | TCP check of the IMAP port | Liveness probe |
| `readinessProbe` | object | TCP check of the IMAP port | Readiness probe |
| `nodeSelector` | object | `{}` | Node selector for the pod |
| `tolerations` | list | `[]` | Tolerations for the pod |
| `affinity` | object | `{}` | Affinity rules for the pod |

## Values the OpenGovMail chart sets

The OpenGovMail chart's `values.yaml` changes these defaults:

| Key | Value | Why |
|-----|-------|-----|
| `raven.hostPort.enabled` | `true` | Mail apps connect to the node's IP address, and Raven sees their real IP addresses. |
| `raven.tls.certManagerKeys` | `true` | Raven uses the cert-manager certificate of `global.mailHostname`, which renews by itself. |
| `raven.thunder.idpSecretName` | `opengovmail-raven-idp` | The OpenGovMail chart creates this Secret from `global.ravenIdp`. |
| `raven.thunder.resourceIdentifier` | `https://localhost:8090/mcp` | The bundled ThunderID registers its System resource server with this identifier, whatever its public address. With an external ThunderID, use the identifier it registered. |

## Configuration and secrets

The chart renders Raven's `raven.yaml` and `delivery.yaml` from the values above, into the `<release-name>-raven-config` Secret. It's a Secret, not a ConfigMap, because both files contain the S3 secret key. A change to them restarts the pod.

Raven needs `global.domain`. It derives its mail hostname from it, `mail.<domain>` unless `global.mailHostname` is set.

## Persistence

The `<release-name>-raven-data` volume, mounted at `/app/data`, holds the mailbox databases. Attachments are in the S3 bucket, not on this volume. [Back up OpenGovMail](../../../../docs/how-to/back-up.md) covers both.

The container's root filesystem is read-only. Raven also writes its Unix sockets and temporary files to `emptyDir` volumes at `/var/run/raven`, `/var/spool/postfix/private` and `/tmp`.

## Test

`helm test` runs a pod that checks that the IMAP, LMTP and socketmap ports of the Raven Service accept connections.

```bash
helm test opengovmail -n opengovmail
```
