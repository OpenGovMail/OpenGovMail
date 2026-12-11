# Back up OpenGovMail

## Overview

This procedure sets up the scheduled backups of OpenGovMail, starts a backup by hand and checks it. Each backup copies the mailboxes, attachments, DKIM keys, users and the chart's generated Secrets, and Nextcloud and Tuwunel when they're on. restic encrypts the copy and sends it to S3-compatible storage off the node. [Backups](../concepts/backups.md) explains what is copied and why.

Backups are on by default. The chart doesn't install or upgrade until you set up where they go, or turn them off with `backup.enabled: false`.

This page is for chart 0.7.0 and later.

## Before you start

- Get S3-compatible storage that isn't on the OpenGovMail node, such as a storage service from a cloud provider or a different server. A backup on the same node doesn't survive losing the node.
- Create an empty bucket for the backups, such as `opengovmail-backups`. restic doesn't create a missing bucket.
- Create an access key that can read and write that bucket only.
- Make sure that the volumes of Raven, ThunderID, OpenDKIM, Nextcloud and Tuwunel are on one node. A single-node installation meets this. The volumes are ReadWriteOnce, so one backup pod must mount all of them on the same node.
- Make sure that the node has free disk space for one copy of the attachments and of the Nextcloud files. The backup copies them to the node's disk before restic sends them.

## Set up backups

1. Choose a password for the backup repository, for example with `openssl rand -base64 32`. Save it in your organization's password manager, outside the cluster.

   Without this password, nobody can read the backups. A lost cluster loses the Secret that holds it.

2. Create the Secret that holds the password and the access key. For a new installation, create the namespace first with `kubectl create namespace opengovmail`.

   ```bash
   kubectl create secret generic opengovmail-backup -n opengovmail \
     --from-literal=RESTIC_PASSWORD='<repository-password>' \
     --from-literal=AWS_ACCESS_KEY_ID='<access-key-id>' \
     --from-literal=AWS_SECRET_ACCESS_KEY='<secret-access-key>'
   ```

   Every key in the Secret goes to restic as an environment variable. If your storage needs a region, add it with `--from-literal=AWS_DEFAULT_REGION='<region>'`.

3. Add a `backup` block to your values file. Replace the repository with the address of your storage and your bucket:

   ```yaml
   backup:
     enabled: true
     repository: s3:https://s3.example.com/opengovmail-backups
     existingSecret: opengovmail-backup
     # Optional. The defaults are a backup every day at 03:00, in the time zone
     # of the cluster, and 7 daily, 4 weekly and 6 monthly snapshots.
     schedule: "0 3 * * *"
     timeZone: Europe/Berlin
   ```

   [Helm values](../reference/helm-values.md#backups) lists every backup setting, such as the retention and turning off a part of the backup.

4. Apply the change. For a new installation, install the chart as in [Step 6 of the installation guide](../installation-guide.md#step-6-install-the-chart). Otherwise, do an upgrade with the version that you have now. [Upgrade OpenGovMail](upgrade.md) gives the command.
5. Make sure that the CronJob exists:

   ```bash
   kubectl get cronjob opengovmail-backup -n opengovmail
   ```

## Start a backup by hand

Start a backup now, to check the settings before the first scheduled run:

```bash
kubectl create job opengovmail-backup-manual --from=cronjob/opengovmail-backup -n opengovmail
kubectl wait job/opengovmail-backup-manual -n opengovmail --for=condition=Complete --timeout=6h
```

If the backup fails, the command waits until the timeout. Read the log, as in [Check a backup](#check-a-backup), to see what failed.

The first backup takes the longest, because it sends all the data. Later backups send only the changes.

Delete the Job when you've checked it. Then you can use the same name again:

```bash
kubectl delete job opengovmail-backup-manual -n opengovmail
```

## Check a backup

1. Show the recent backup Jobs. A good backup shows `Complete`:

   ```bash
   kubectl get jobs -n opengovmail -l app.kubernetes.io/component=backup
   ```

2. Read the log of a Job. Replace `<job-name>` with a name from the list:

   ```bash
   kubectl logs job/<job-name> -n opengovmail --all-containers --prefix
   ```

   Each part of the backup writes a `backup:` line, and the last line is `backup: done`. If a part fails, its line starts with `backup: FAILED:` and says what to check, such as the repository address, the password or the access key.

A failed backup doesn't retry. The Job keeps its log, and the next scheduled backup starts again from the beginning. Kubernetes keeps the last 3 complete and the last 3 failed Jobs.

## List the snapshots

Each backup is one snapshot in the restic repository. To list them, run restic in a pod that has the same Secret.

1. Start the pod. Replace the repository with the value of `backup.repository`:

   ```bash
   kubectl apply -n opengovmail -f - <<'EOF'
   apiVersion: v1
   kind: Pod
   metadata:
     name: restic
   spec:
     restartPolicy: Never
     securityContext:
       runAsNonRoot: true
       runAsUser: 65534
       runAsGroup: 65534
       seccompProfile: {type: RuntimeDefault}
     containers:
       - name: restic
         image: restic/restic:0.20.0
         command: ["sleep", "3600"]
         envFrom:
           - secretRef: {name: opengovmail-backup}
         env:
           - {name: RESTIC_REPOSITORY, value: "s3:https://s3.example.com/opengovmail-backups"}
           - {name: RESTIC_CACHE_DIR, value: /tmp/restic-cache}
         securityContext:
           allowPrivilegeEscalation: false
           capabilities: {drop: ["ALL"]}
   EOF
   kubectl wait pod/restic -n opengovmail --for=condition=Ready --timeout=2m
   ```

2. List the snapshots:

   ```bash
   kubectl exec restic -n opengovmail -- restic snapshots
   ```

   Each snapshot shows an ID, the time of the backup and the release name as the host.

3. To see what a snapshot holds, read its record. It names the chart version and when each part was copied. Replace `<snapshot-id>` with an ID from the list, or use `latest`:

   ```bash
   kubectl exec restic -n opengovmail -- restic dump <snapshot-id> /backup/opengovmail-backup.txt
   ```

4. From time to time, check that the repository is complete. The check reads the repository's index and structure, not every file:

   ```bash
   kubectl exec restic -n opengovmail -- restic check
   ```

5. Delete the pod:

   ```bash
   kubectl delete pod restic -n opengovmail
   ```

A backup is only useful if it restores. Test a restore onto a separate cluster before you rely on the backups, and again after major upgrades. [Restore OpenGovMail](restore.md) gives the steps.

## See also

- [Backups](../concepts/backups.md)
- [Restore OpenGovMail](restore.md)
- [Helm values](../reference/helm-values.md#backups)
- [restic documentation](https://restic.readthedocs.io/)
