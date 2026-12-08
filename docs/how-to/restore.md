# Restore OpenGovMail

<!-- CI runs these steps with test/install/restore.sh. Change the script with this page. -->

## Overview

This procedure restores OpenGovMail from a backup onto a new cluster, for example after the loss of a server. You install the chart again with the Secrets from the backup, stop the services, put back each volume and bucket, and start the services again. Users then sign in with the same accounts and passwords, and find their mail, files and chats as they were at the time of the backup.

[Back up OpenGovMail](back-up.md) describes the backups that this procedure uses. [Backups](../concepts/backups.md) explains what each backup holds.

This page is for chart 0.7.0 and later.

## Before you start

- Get the restic repository address (`backup.repository`), the repository password and an access key for the bucket. The repository password is in your organization's password manager. Without it, nobody can read the backups.
- Get your values file. Use the same release name and namespace as the old installation. The commands below use `opengovmail` for both.
- Set up the new cluster. Do steps 2 to 4 of the [installation guide](../installation-guide.md#installation-steps): the firewall, Kubernetes, Helm, cert-manager and the certificate issuers.
- Change the DNS records of your domains to the IP address of the new server, as in [Step 1 of the installation guide](../installation-guide.md#step-1-add-dns-records). If the IP address changes, also change the SPF record and the reverse DNS (PTR) record. The DKIM record stays the same, because the restore brings back the DKIM keys.
- Plan for downtime. Mail that other servers send during the restore waits on those servers and arrives when Postfix starts again. Mail that arrived at the old server after the backup is lost.

Run the commands of this page in one shell session. Set these variables first:

```bash
NS=opengovmail
RELEASE=opengovmail
REPOSITORY='s3:https://s3.example.com/opengovmail-backups'
```

## Choose a snapshot

1. Create the namespace and the backup Secret, with the same password and access key as the old installation:

   ```bash
   kubectl create namespace $NS
   kubectl create secret generic opengovmail-backup -n $NS \
     --from-literal=RESTIC_PASSWORD='<repository-password>' \
     --from-literal=AWS_ACCESS_KEY_ID='<access-key-id>' \
     --from-literal=AWS_SECRET_ACCESS_KEY='<secret-access-key>'
   ```

   If the old Secret had more keys, such as `AWS_DEFAULT_REGION`, add them too. If your values file names a different Secret in `backup.existingSecret`, use that name in place of `opengovmail-backup` on this page.

2. Start a pod that runs restic:

   ```bash
   kubectl apply -n $NS -f - <<EOF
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
         command: ["sleep", "86400"]
         envFrom:
           - secretRef: {name: opengovmail-backup}
         env:
           - {name: RESTIC_REPOSITORY, value: "$REPOSITORY"}
           - {name: RESTIC_CACHE_DIR, value: /tmp/restic-cache}
         securityContext:
           allowPrivilegeEscalation: false
           capabilities: {drop: ["ALL"]}
   EOF
   kubectl wait pod/restic -n $NS --for=condition=Ready --timeout=2m
   ```

3. List the snapshots, and choose one. Usually this is the newest:

   ```bash
   kubectl exec restic -n $NS -- restic snapshots
   SNAPSHOT=<snapshot-id>
   ```

4. Read the record of the snapshot. Note the chart version on the `chart:` line:

   ```bash
   kubectl exec restic -n $NS -- restic dump $SNAPSHOT /backup/opengovmail-backup.txt
   ```

## Restore the Secrets and install the chart

1. Restore the Secrets that the chart generated:

   ```bash
   for f in $(kubectl exec restic -n $NS -- restic ls $SNAPSHOT /backup/secrets/manifests | grep '\.json$'); do
     kubectl exec restic -n $NS -- restic dump $SNAPSHOT "$f" | kubectl create -n $NS -f -
   done
   ```

   The chart keeps a Secret that already exists. So Raven, ThunderID, Nextcloud and Tuwunel get the same credentials as before, and the ThunderID administrator keeps the old password.

2. Install the chart, with the chart version from the record and your values file:

   ```bash
   helm install $RELEASE oci://ghcr.io/opengovmail/charts/opengovmail \
     --version <version> \
     -f ~/my-values.yaml \
     --namespace $NS
   ```

   Don't give `global.thunderAdmin.password`, `global.ravenIdp.clientSecret` or `global.ravenIdp.directAuthSecret`. The chart reads them from the restored Secrets.

3. Wait until all the pods show `Running` or `Completed`. The new installation must finish its own setup before you replace its data:

   ```bash
   kubectl get pods -n $NS --watch
   ```

## Stop the services

1. If your values file turns on backups, pause them, so that no backup runs while you restore:

   ```bash
   kubectl patch cronjob $RELEASE-backup -n $NS -p '{"spec":{"suspend":true}}'
   ```

2. Stop the services whose data you restore. Leave out Nextcloud and Tuwunel if they aren't on:

   ```bash
   kubectl scale deployment -n $NS --replicas=0 \
     $RELEASE-raven $RELEASE-postfix $RELEASE-thunderid-deployment $RELEASE-nextcloud
   kubectl scale statefulset -n $NS --replicas=0 $RELEASE-opendkim $RELEASE-tuwunel
   ```

3. Wait until their pods are gone. A pod that is still stopping can write to a volume while you restore it:

   ```bash
   until [ -z "$(kubectl get pods -n $NS \
       -l 'app.kubernetes.io/name in (raven,postfix,thunderid,nextcloud,opendkim,tuwunel)' \
       --field-selector=status.phase!=Succeeded,status.phase!=Failed -o name)" ]; do
     sleep 5
   done
   ```

   SeaweedFS and the Nextcloud PostgreSQL keep running. The restore writes the buckets and the Nextcloud database through them.

## Restore the volumes

Each volume is restored by a pod that runs as root, so it can give each file its original owner and mode. The backup records them next to each copy. If your namespace enforces a Pod Security Standard, allow root pods in it for the restore.

1. Add the restore script to the cluster:

   ```bash
   kubectl apply -n $NS -f - <<'EOF'
   apiVersion: v1
   kind: ConfigMap
   metadata:
     name: opengovmail-restore
   data:
     restore-volume.sh: |
       set -eu
       restic restore "$SNAPSHOT" --target /restore \
         --include "/backup/$PART" --include "/backup/$PART.permissions.txt"
       src="/restore/backup/$PART"
       [ -d "$src" ] || { echo "restore: FAILED: $PART is not in snapshot $SNAPSHOT" >&2; exit 1; }
       mkdir -p "$DIR"
       case "$PART" in
         */databases)
           # Remove the new installation's databases with their write-ahead
           # logs, so SQLite can't apply a new log to a restored database.
           find "$DIR" -maxdepth 1 \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' \) -delete ;;
         *)
           find "$DIR" -mindepth 1 -delete ;;
       esac
       cp -a "$src/." "$DIR/"
       cd "$DIR"
       grep -v '^#' "$src.permissions.txt" | while read -r mode uid gid path; do
         [ -e "$path" ] || [ -L "$path" ] || continue
         chown -h "$uid:$gid" "$path"
         [ -L "$path" ] || chmod "$mode" "$path"
       done
       echo "restore: restored $PART"
   EOF
   ```

2. Define two shell functions. `restore_volume` restores one part of the snapshot into a folder of a volume, and `finish` waits for a restore pod, shows its log and deletes it:

   ```bash
   finish() {
     until kubectl get pod "$1" -n $NS -o jsonpath='{.status.phase}' | grep -qE 'Succeeded|Failed'; do sleep 5; done
     kubectl logs "$1" -n $NS --all-containers
     echo "$1: $(kubectl get pod "$1" -n $NS -o jsonpath='{.status.phase}')"
     kubectl delete pod "$1" -n $NS
   }

   restore_volume() {  # restore_volume <claim> <part of the snapshot> <folder in the volume>
     kubectl apply -n $NS -f - <<EOF
   apiVersion: v1
   kind: Pod
   metadata:
     name: restore-volume
   spec:
     restartPolicy: Never
     containers:
       - name: restore
         image: restic/restic:0.20.0
         command: ["/bin/sh", "/scripts/restore-volume.sh"]
         envFrom:
           - secretRef: {name: opengovmail-backup}
         env:
           - {name: RESTIC_REPOSITORY, value: "$REPOSITORY"}
           - {name: RESTIC_CACHE_DIR, value: /restore/.cache}
           - {name: SNAPSHOT, value: "$SNAPSHOT"}
           - {name: PART, value: "$2"}
           - {name: DIR, value: "/volume/$3"}
         volumeMounts:
           - {name: scripts, mountPath: /scripts}
           - {name: volume, mountPath: /volume}
           - {name: restore, mountPath: /restore}
     volumes:
       - name: scripts
         configMap: {name: opengovmail-restore}
       - name: volume
         persistentVolumeClaim: {claimName: "$1"}
       - name: restore
         emptyDir: {}
   EOF
     finish restore-volume
   }
   ```

3. Restore the mailboxes, the ThunderID data and the DKIM keys. Each command must end with `restore-volume: Succeeded`:

   ```bash
   restore_volume $RELEASE-raven-data raven/databases databases
   restore_volume $RELEASE-thunderid-database-pvc thunderid/databases .
   restore_volume $RELEASE-thunderid-certs-pvc thunderid/certs .
   restore_volume $RELEASE-thunderid-secrets-pvc thunderid/secrets .
   restore_volume keys-$RELEASE-opendkim-0 dkim/keys .
   ```

4. If Nextcloud is on, restore its folders:

   ```bash
   for d in config custom_apps themes data; do
     restore_volume $RELEASE-nextcloud-nextcloud nextcloud-volume/$d $d
   done
   ```

   These are the folders for the default Nextcloud persistence settings. If you set `nextcloud.nextcloud.persistence.subPath`, put that path before each folder name. If you set `nextcloud.persistence.nextcloudData.enabled`, restore `data` into the `$RELEASE-nextcloud-nextcloud-data` claim instead.

5. If Tuwunel is on, restore its database backups and its uploaded media:

   ```bash
   restore_volume backups-$RELEASE-tuwunel-0 tuwunel/database .
   restore_volume data-$RELEASE-tuwunel-0 tuwunel/media media
   ```

## Restore the buckets and the Nextcloud database

1. Define a function that copies a bucket from the snapshot back to SeaweedFS:

   ```bash
   restore_bucket() {  # restore_bucket <part of the snapshot> <bucket> <Secret with the S3 keys> <S3 host>
     kubectl apply -n $NS -f - <<EOF
   apiVersion: v1
   kind: Pod
   metadata:
     name: restore-bucket
   spec:
     restartPolicy: Never
     initContainers:
       - name: restic
         image: restic/restic:0.20.0
         args: ["restore", "$SNAPSHOT", "--target", "/restore", "--include", "/backup/$1"]
         envFrom:
           - secretRef: {name: opengovmail-backup}
         env:
           - {name: RESTIC_REPOSITORY, value: "$REPOSITORY"}
           - {name: RESTIC_CACHE_DIR, value: /restore/.cache}
         volumeMounts:
           - {name: restore, mountPath: /restore}
     containers:
       - name: rclone
         image: rclone/rclone:1.76.0
         args: ["copy", "/restore/backup/$1/bucket", "s3:$2", "--stats-one-line", "--stats", "60s"]
         env:
           - {name: RCLONE_CONFIG_S3_TYPE, value: s3}
           - {name: RCLONE_CONFIG_S3_PROVIDER, value: SeaweedFS}
           - {name: RCLONE_CONFIG_S3_ENDPOINT, value: "http://$4:8333"}
           - name: RCLONE_CONFIG_S3_ACCESS_KEY_ID
             valueFrom: {secretKeyRef: {name: "$3", key: accessKey}}
           - name: RCLONE_CONFIG_S3_SECRET_ACCESS_KEY
             valueFrom: {secretKeyRef: {name: "$3", key: secretKey}}
         volumeMounts:
           - {name: restore, mountPath: /restore}
     volumes:
       - name: restore
         emptyDir: {}
   EOF
     finish restore-bucket
   }
   ```

   The pod copies the bucket to the node's disk first, so the node needs free space for it.

2. Restore the attachments. The command must end with `restore-bucket: Succeeded`:

   ```bash
   restore_bucket attachments email-attachments $RELEASE-seaweedfs-s3 seaweedfs-s3
   ```

   These are the default bucket and host. If you changed `raven.blobStorage.bucket` or `global.serviceNames.s3`, use your values.

3. If Nextcloud is on, restore its files:

   ```bash
   restore_bucket nextcloud-files \
     "$(kubectl get secret nextcloud-s3 -n $NS -o jsonpath='{.data.bucket}' | base64 -d)" nextcloud-s3 \
     "$(kubectl get secret nextcloud-s3 -n $NS -o jsonpath='{.data.host}' | base64 -d)"
   ```

4. If Nextcloud is on, restore its database. The restore replaces the database that the new installation made:

   ```bash
   kubectl apply -n $NS -f - <<EOF
   apiVersion: v1
   kind: Pod
   metadata:
     name: restore-nextcloud-database
   spec:
     restartPolicy: Never
     initContainers:
       - name: restic
         image: restic/restic:0.20.0
         args: ["restore", "$SNAPSHOT", "--target", "/restore", "--include", "/backup/nextcloud-database"]
         envFrom:
           - secretRef: {name: opengovmail-backup}
         env:
           - {name: RESTIC_REPOSITORY, value: "$REPOSITORY"}
           - {name: RESTIC_CACHE_DIR, value: /restore/.cache}
         volumeMounts:
           - {name: restore, mountPath: /restore}
     containers:
       - name: postgres
         image: $(kubectl get statefulset $RELEASE-nextcloud-postgres -n $NS -o jsonpath='{.spec.template.spec.containers[0].image}')
         command: ["pg_restore", "--clean", "--if-exists", "--create", "--exit-on-error",
                   "--dbname", "postgres", "/restore/backup/nextcloud-database/nextcloud.dump"]
         env:
           - {name: PGHOST, value: nextcloud-postgres}
           - {name: PGUSER, value: nextcloud}
           - name: PGPASSWORD
             valueFrom: {secretKeyRef: {name: nextcloud-postgres, key: password}}
         volumeMounts:
           - {name: restore, mountPath: /restore}
     volumes:
       - name: restore
         emptyDir: {}
   EOF
   finish restore-nextcloud-database
   ```

   These are the default PostgreSQL settings. If you changed `nextcloudDeps.postgres`, use your values for the host, the user and the Secret.

## Restore the Tuwunel database

If Tuwunel is on, load its database from the backup that you restored to its `backups` volume. Tuwunel does this itself when it starts with `--restore-backup`:

```bash
kubectl apply -n $NS -f - <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: restore-tuwunel
spec:
  restartPolicy: Never
  securityContext: {runAsUser: 1000, runAsGroup: 1000, runAsNonRoot: true, fsGroup: 1000}
  containers:
    - name: restore
      image: $(kubectl get statefulset $RELEASE-tuwunel -n $NS -o jsonpath='{.spec.template.spec.containers[0].image}')
      args: ["--restore-backup", "--maintenance", "--execute", "server shutdown"]
      env: [{name: TUWUNEL_CONFIG, value: /etc/tuwunel/tuwunel.toml}]
      volumeMounts:
        - {name: config, mountPath: /etc/tuwunel/tuwunel.toml, subPath: tuwunel.toml}
        - {name: oidc, mountPath: /etc/tuwunel/oidc}
        - {name: data, mountPath: /var/lib/tuwunel}
        - {name: backups, mountPath: /var/lib/tuwunel-backups}
  volumes:
    - {name: config, configMap: {name: $RELEASE-tuwunel}}
    - {name: oidc, secret: {secretName: tuwunel-idp, optional: true}}
    - {name: data, persistentVolumeClaim: {claimName: data-$RELEASE-tuwunel-0}}
    - {name: backups, persistentVolumeClaim: {claimName: backups-$RELEASE-tuwunel-0}}
EOF
finish restore-tuwunel
```

The log must show `Restored database backup`. Tuwunel loads the newest backup in the volume, which is the one the backup run made.

## Start the services and check them

1. Start the services that you stopped. Leave out Nextcloud and Tuwunel if they aren't on:

   ```bash
   kubectl scale deployment -n $NS --replicas=1 \
     $RELEASE-thunderid-deployment $RELEASE-raven $RELEASE-postfix $RELEASE-nextcloud
   kubectl scale statefulset -n $NS --replicas=1 $RELEASE-opendkim $RELEASE-tuwunel
   kubectl get pods -n $NS --watch
   ```

2. Remove the restic pod and the restore script:

   ```bash
   kubectl delete pod restic -n $NS
   kubectl delete configmap opengovmail-restore -n $NS
   ```

3. Check sign-in. Open the ThunderID console and sign in as `admin` with the old password. Make sure that the users, groups and organization units are there.
4. Check mail. Sign in to a mail app with an existing account. Make sure that the old messages are there and that their attachments open.
5. Check DKIM. Send a message to a mailbox at a different provider, and open its headers. They must show `dkim=pass` for your domain.
6. If Nextcloud is on, sign in to it. Make sure that the files and calendars are there. If Tuwunel is on, sign in to Element and make sure that the rooms and their messages are there.
7. If you paused the backups, start them again. Then start a backup by hand, as in [Back up OpenGovMail](back-up.md#start-a-backup-by-hand):

   ```bash
   kubectl patch cronjob $RELEASE-backup -n $NS -p '{"spec":{"suspend":false}}'
   ```

## See also

- [Back up OpenGovMail](back-up.md)
- [Backups](../concepts/backups.md)
- [Installation guide](../installation-guide.md)
- [Tuwunel backups](../../charts/opengovmail/charts/tuwunel/README.md#backups)
- [restic documentation](https://restic.readthedocs.io/)
