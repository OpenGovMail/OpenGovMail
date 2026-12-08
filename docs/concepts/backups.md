# Backups

OpenGovMail backs itself up with CronJobs in the Helm chart. Each run copies the data that a new cluster needs to bring back mail, attachments, DKIM keys, users and the chart's generated Secrets, encrypts it with [restic](https://restic.net/) and sends it to S3-compatible storage that you choose, off the node. Backups are on by default: the chart doesn't install until you give it the storage and a Secret, or turn backups off with `backup.enabled: false`.

> This page describes the backup design, from chart 0.7.0. [Back up OpenGovMail](../how-to/back-up.md) turns backups on, and [Restore OpenGovMail](../how-to/restore.md) restores them onto a new cluster.

## Background

`helm rollback` restores Kubernetes resources, not data. Without a backup, a failed disk, a lost server or a bad upgrade can cost you every mailbox. A backup that stays on the same node doesn't survive losing that node, so OpenGovMail sends every backup somewhere else.

A backup run doesn't stop the services. Mail keeps arriving and users keep working while it runs.

## What is backed up

Each run copies the following data. The names are the volume and Secret names that the chart creates, without the release name.

| Data | Where it lives | How it's copied |
|---|---|---|
| Mailboxes | Raven volume `raven-data`: `shared.db` and one `user_<email>.db` per mailbox | SQLite online backup |
| Attachments | SeaweedFS bucket `email-attachments`, as `blobs/<sha256>` | Bucket copy, after the mailboxes |
| DKIM keys | OpenDKIM volume `keys` | File copy |
| Users, groups and organization units | ThunderID volumes `thunderid-database-pvc`, `thunderid-certs-pvc` and `thunderid-secrets-pvc` | SQLite online backup for the three databases, file copy for the rest |
| Generated credentials | Secrets such as `opengovmail-raven-idp`, `opengovmail-thunder-admin`, `nextcloud-idp` and `tuwunel-idp`, and the S3, PostgreSQL and TURN Secrets | Exported, and kept only inside the encrypted backup |
| Files and calendars, when Nextcloud is on | Nextcloud PostgreSQL, the `nextcloud` volume and the `nextcloud` bucket | `pg_dump`, then a file and bucket copy |
| Chat, when Tuwunel is on | The Tuwunel database | Tuwunel's online backup to its `backups` volume, which the run then copies |

Losing the DKIM keys means publishing a new DKIM record in DNS. Losing the generated Secrets means Raven, ThunderID and the collaboration services no longer agree on their credentials, so a restore brings the Secrets back first.

Some data isn't backed up, because the services rebuild it or because it's short-lived:

- Logs.
- The Valkey cache, including Rspamd's learned Bayes data. Rspamd starts learning again after a restore.
- The Postfix mail queue. Mail still waiting in the queue when the server is lost doesn't come back with a restore.

## Order of a backup run

A run copies the databases before the buckets that they point to, and prunes old snapshots last:

```mermaid
flowchart LR
    A["Databases: Raven, ThunderID, Nextcloud PostgreSQL"] --> B["Buckets: email-attachments, nextcloud"]
    B --> C["Prune old snapshots"]
```

The DKIM keys, the other volumes and the generated Secrets are copied in the same run.

The order keeps a restore consistent. Raven stores each attachment as a blob named after its SHA-256 hash, and never deletes a blob. A message in a database copy points to blobs that already exist, so a bucket copied after the databases holds every blob that they refer to. The bucket can also hold newer blobs that no database copy refers to yet. They take space but do no harm.

Each snapshot records which database copy goes with which bucket copy, so a restore pairs them.

## Schedule and retention

By default, a backup runs once a day. You change it with `backup.schedule`.

restic keeps a set of snapshots and removes the rest after each run. By default it keeps:

- 7 daily snapshots
- 4 weekly snapshots
- 6 monthly snapshots

You change the policy with `backup.retention`.

## Encryption

restic encrypts every snapshot before it leaves the cluster, with a password that you choose. You give the password, with the S3 access keys, in a Secret named by `backup.existingSecret`. The chart never generates or stores a default.

Keep a copy of the password outside the cluster, such as in your organization's password manager. Losing the cluster loses the Secret, and without the password nobody, including you, can read the backups.

## Volumes that one node can mount

Every OpenGovMail volume is ReadWriteOnce, so only one node can mount it at a time. Each backup Job runs on the node of the pod that uses the volume, with pod affinity, and reads the volume there. The services keep running while the Job reads.

## Recovery point and recovery time

The recovery point objective (RPO) is how much recent data you can lose. It follows the backup schedule: with a daily backup, a restore brings back the state of up to 24 hours earlier. To lose less, run backups more often.

The recovery time objective (RTO) is how long a restore can take. It depends on the size of your mailboxes and attachments, the speed of your storage and network, and the time to set up a new cluster, so OpenGovMail doesn't fix one for you. Set a target for your deployment, and measure it with a [test restore](../how-to/restore.md) before you rely on it. The project's CI also restores a test installation on every change to the chart. It backs up a message with an attachment, deletes the installation and restores it with the steps of the restore page, then checks that the message, the attachment and the DKIM key are the same as before.

## Comparison with other approaches

| | Chart CronJobs with restic | Velero | Volume snapshots only |
|---|---|---|---|
| Extra cluster software | None | A cluster-wide controller, and snapshot support or a node agent | A CSI driver with snapshot support |
| Consistent SQLite and PostgreSQL copies | Yes, with the online backup and `pg_dump` | No, not by itself | No, not by itself |
| Leaves the node | Yes, to your S3-compatible storage | Yes | Depends on the storage |
| Encrypted | Yes, by restic | Depends on the storage | Depends on the storage |

## Related resources

- [Overview of the architecture](architecture.md)
- [Back up OpenGovMail](../how-to/back-up.md)
- [Restore OpenGovMail](../how-to/restore.md)
- [Upgrade OpenGovMail](../how-to/upgrade.md)
- [Tuwunel backups](../../charts/opengovmail/charts/tuwunel/README.md#backups)
- [restic documentation](https://restic.readthedocs.io/)
