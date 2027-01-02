# Helm values

This page gives the values that you will possibly set in your values file. All the values, with comments, are in [values.yaml](../../charts/opengovmail/values.yaml) and in the `values.yaml` of each subchart in [charts/opengovmail/charts/](../../charts/opengovmail/charts). [values-example.yaml](../../charts/opengovmail/values-example.yaml) is a complete values file. You can start from it.

Give secrets on the command line. Do not put them in the values file. Read [Secrets](#secrets).

## Domain and certificates

| Field | Description | Example |
|---|---|---|
| `global.domain` | Required. The mail domain. Hostnames, certificate names and service settings all come from it. | `example.com` |
| `global.mailHostname` | Hostname of the mail server. Empty uses `mail.<domain>`. | `mail.example.com` |
| `global.tls.enabled` | Whether the chart requests certificates from cert-manager. | `true` |
| `global.tls.issuer` | ClusterIssuer to use. Defaults to `le-staging`. Production needs `le-prod`. | `le-prod` |
| `global.tls.renewBefore` | How long before expiry to renew. | `720h` |
| `global.tls.domains` | Names on the certificates. Empty uses `mail.<domain>` and `<domain>`. Set only to add names. | `[]` |

## Mail

| Field | Description | Example |
|---|---|---|
| `postfix.enabled` | Run Postfix. | `true` |
| `postfix.nodeSelector` | Labels of the node that Postfix runs on. On a cluster with more than one node, choose the node that has the public IP address and the matching DNS records. | `{kubernetes.io/hostname: mail-node}` |
| `postfix.tolerations` | Node taints that the Postfix pod tolerates. | `[{key: dedicated, operator: Equal, value: mail, effect: NoSchedule}]` |
| `postfix.affinity` | Affinity rules for the Postfix pod. | `{}` |
| `postfix.podAnnotations` | Annotations added to the Postfix pod, for example for monitoring or backup tools. | `{example.com/team: mail}` |
| `opendkim.enabled` | Run OpenDKIM. | `true` |
| `opendkim.domains` | Domains to sign for. Empty signs for `global.domain` with selector `mail`. | `[{domain: example.com, dkimSelector: mail}]` |
| `opendkim.nodeSelector` | Labels of the node that OpenDKIM runs on. With backups on, it must be the same node as Raven. | `{kubernetes.io/hostname: mail-node}` |
| `opendkim.tolerations` | Node taints that the OpenDKIM pod tolerates. | `[{key: dedicated, operator: Equal, value: mail, effect: NoSchedule}]` |
| `opendkim.affinity` | Affinity rules for the OpenDKIM pod. | `{}` |
| `raven.enabled` | Run Raven. | `true` |
| `raven.organizationUnitDomains` | Mail domains each ThunderID organization unit owns, keyed by its ID, main domain first. Empty gives the bundled `default` unit `global.domain`. Required with an external ThunderID. | `{"<ou-id>": ["example.com"]}` |
| `raven.persistence.size` | Size of Raven's mailbox volume. | `5Gi` |

## Autodiscovery

| Field | Description | Example |
|---|---|---|
| `autodiscover.enabled` | Run the autodiscovery Deployment, Service and Ingress. TLS follows `global.tls`, with one certificate per domain from `global.tls.issuer`. | `false` |
| `autodiscover.domains` | Domains to answer for. Empty answers for `global.domain`; a list replaces that entry. All domains point at `global.mailHostname` or `mail.<domain>`. The Ingress routes `autoconfig.<domain>` and `autodiscover.<domain>` for each entry. | `[example.com, example.org]` |
| `autodiscover.image.repository` | Image that serves the responses. | `nginx/nginx-unprivileged` |
| `autodiscover.image.tag` | Image tag. | `1.30-alpine3.24` |
| `autodiscover.image.pullPolicy` | Image pull policy. | `IfNotPresent` |
| `autodiscover.resources` | Resource requests and limits for the container. | `{requests: {cpu: 10m, memory: 16Mi}}` |

## Spam filtering

| Field | Description | Example |
|---|---|---|
| `rspamd.enabled` | Run Rspamd and check incoming mail with it. Set `global.rspamd.enabled` to the same value. | `false` |
| `global.rspamd.enabled` | Whether Postfix sends mail through Rspamd. Postfix can't read `rspamd.enabled`, so it reads this instead. The render fails if it differs from `rspamd.enabled`. | `false` |
| `unbound.enabled` | Run Unbound, a DNS resolver for Rspamd's blocklist lookups. | `false` |
| `valkey.enabled` | Run Valkey, Rspamd's storage. | `false` |
| `valkey.networkPolicy.enabled` | Create a NetworkPolicy that limits which pods can connect to Valkey. Needs a network plugin that enforces NetworkPolicy. | `false` |
| `valkey.networkPolicy.allowedIngressFrom` | Pods allowed to connect to Valkey, as NetworkPolicy `from` entries. Empty allows every pod in the same namespace. To allow only Rspamd, match its label `app.kubernetes.io/name: rspamd`. | `[{podSelector: {matchLabels: {app.kubernetes.io/name: rspamd}}}]` |
| `unbound.networkPolicy.enabled` | Create a NetworkPolicy that limits which pods can connect to Unbound. Needs a network plugin that enforces NetworkPolicy. | `false` |
| `unbound.networkPolicy.allowedIngressFrom` | Pods allowed to connect to Unbound, as NetworkPolicy `from` entries. Empty allows every pod in the same namespace. To allow only Rspamd, match its label `app.kubernetes.io/name: rspamd`. | `[]` |

## Identity

| Field | Description | Example |
|---|---|---|
| `thunderid.enabled` | Run the bundled ThunderID. | `true` |
| `global.thunder.url` | An external ThunderID to use instead, with `thunderid.enabled: false`. Empty uses the bundled one at `https://<domain>:8090`. | `https://thunder.example.com` |
| `raven.thunder.resourceIdentifier` | The resource server Raven asks ThunderID for a token to. Keep the default with the bundled ThunderID. With an external one, use the identifier it registered for its System resource server. | `https://localhost:8090/mcp` |
| `thunderid.configuration.server.publicUrl` | ThunderID's public address. Must match `global.domain`. | `https://example.com:8090` |
| `thunderid.configuration.gateClient.hostname` | ThunderID's sign-in page hostname. Must match `global.domain`. | `example.com` |
| `thunderid.declarativeResources.secret.name` | The certificate Secret that ThunderID uses. With `thunderid-tls`, the chart gets the certificate before the ThunderID setup job. With a different name, you must supply the Secret yourself. | `thunderid-tls` |

## Storage

| Field | Description | Example |
|---|---|---|
| `seaweedfs.enabled` | Run SeaweedFS for attachments and Nextcloud files. | `true` |
| `seaweedfs.persistence.size` | Size of the object storage volume. | `10Gi` |
| `seaweedfs.podSecurityContext.runAsUser` | The user SeaweedFS runs as. Empty runs it as root, so its namespace needs the `baseline` Pod Security level. To run it as the image's `seaweed` user, set `1000`, with `runAsGroup: 1000` and `runAsNonRoot: true`. Do this only on a new install: SeaweedFS can't open data it wrote as root. Read [Run as a non-root user](../../charts/opengovmail/charts/seaweedfs/README.md#run-as-a-non-root-user). | |
| `global.s3.secretKey` | S3 key shared by SeaweedFS and Raven. Empty derives one from the release name. Set your own in production. | |

## Collaboration

| Field | Description | Example |
|---|---|---|
| `nextcloud.enabled` | Run Nextcloud, with Collabora and Talk. | `false` |
| `nextcloud.nextcloud.host` | Nextcloud's hostname. Must match its ingress. | `cloud.example.com` |
| `nextcloudDeps.turn.externalIP` | The node's public IP address, if it only has a private one. | `12.34.56.78` |
| `nextcloudDeps.registerJob.allowedUserTypes` | ThunderID user types that can sign in to Nextcloud. | `["Person"]` |
| `nextcloudDeps.claims` | ThunderID attributes Nextcloud reads for the display name, email address and other fields. | `{displayName: full_name, email: external_email}` |
| `tuwunel.enabled` | Run Tuwunel, the Matrix server. | `false` |
| `tuwunel.serverName` | The part after the colon in Matrix IDs. Empty uses `global.domain`. You cannot change it after the first start. A change makes it necessary to delete the database. | `example.com` |
| `tuwunel.host` | Matrix hostname. Empty uses `matrix.<serverName>`. | `matrix.example.com` |
| `tuwunel.matrixRtc.enabled` | Run LiveKit for Matrix calls. | `false` |
| `tuwunelDeps.registerJob.allowedUserTypes` | ThunderID user types that can sign in to Matrix. | `["Person"]` |

## Backups

Backups are on by default. You create a Secret with the keys `RESTIC_PASSWORD`, `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, and set `backup.repository` and `backup.existingSecret`. Until you set both, the chart doesn't install or upgrade. To run without backups, set `backup.enabled` to `false`. Keep a copy of `RESTIC_PASSWORD` outside the cluster. Without it, nobody can read the backups.

The volumes are ReadWriteOnce, so each backup runs on one node. Everything it backs up must be on that node: the volumes of Raven, ThunderID, OpenDKIM, Nextcloud and Tuwunel. A single-node install meets this.

| Field | Description | Example |
|---|---|---|
| `backup.enabled` | Run scheduled backups. On by default. `false` installs without backups. | `true` |
| `backup.schedule` | When backups run, as a cron schedule. | `0 3 * * *` |
| `backup.timeZone` | The time zone of the schedule. Empty uses the time zone of the cluster. | `Europe/Berlin` |
| `backup.repository` | The restic repository, on S3-compatible storage off the node. Create its bucket first: with some storage, such as SeaweedFS and AWS S3, restic retries a missing bucket for about 15 minutes, then the run fails. | `s3:https://s3.example.com/opengovmail-backups` |
| `backup.existingSecret` | The Secret that holds the restic password and the S3 access keys. Every key in it goes to restic as an environment variable, so you can add settings such as `AWS_DEFAULT_REGION`. | `opengovmail-backup` |
| `backup.mail.enabled` | Back up Raven's mailboxes and the attachments bucket, when Raven is on. The backup runs on the node of the Raven pod, and needs free disk space there for a copy of the attachments. It copies attachments from the bundled SeaweedFS only. | `true` |
| `backup.thunderid.enabled` | Back up ThunderID's SQLite databases and its certs and secrets volumes, which hold its signing, TLS and encryption keys, when ThunderID is on. Needs `thunderid.persistence.enabled` and `thunderid.setup.enabled`. | `true` |
| `backup.dkim.enabled` | Back up OpenDKIM's private keys, when OpenDKIM is on. Needs `opendkim.persistence.enabled`. | `true` |
| `backup.nextcloud.enabled` | Back up Nextcloud, when it's on: a dump of its database, its `config`, `custom_apps`, `themes` and `data` folders, then its files in SeaweedFS. Like the attachments, the files are copied to the node's disk before restic sends them. Needs `nextcloud.persistence.enabled`. | `true` |
| `backup.tuwunel.enabled` | Back up Tuwunel, when it's on. The backup asks Tuwunel for an online database backup, waits for it, then copies it with the uploaded media. Needs `tuwunel.backup.enabled` and `tuwunel.backup.trigger.enabled`, which are on by default. | `true` |
| `backup.secrets.enabled` | Back up the Secrets the chart generates, such as the ThunderID admin password, the client secrets and the SeaweedFS access keys. A ServiceAccount that can only read those Secrets saves them, and they're kept only in the encrypted restic repository. | `true` |
| `backup.timeoutSeconds` | The longest a backup can take, including the time it waits to start, before it fails. | `21600` |
| `backup.retention.daily`, `backup.retention.weekly`, `backup.retention.monthly` | How many daily, weekly and monthly snapshots to keep after each backup. At least one must be more than 0. | `7`, `4`, `6` |

## Secrets

Give these values with `--set` or `--set-string`. Or put them in a values file that you do not commit.

| Field | Description | When to set |
|---|---|---|
| `global.thunderAdmin.password` | Password for the ThunderID `admin` user. Empty generates one on the first install and keeps it. Set it explicitly when rendering with `helm template`. | Install and upgrade |
| `global.ravenIdp.clientSecret` | The secret that Raven uses to sign in to ThunderID. If you give a different value in an upgrade, the upgrade stops. | First install only |
| `global.ravenIdp.directAuthSecret` | The secret that protects the password check of ThunderID. Raven and ThunderID both read it from the Raven Secret. | First install only |
