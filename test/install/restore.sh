#!/usr/bin/env bash
# Restores OpenGovMail from its newest backup into an empty namespace, following
# docs/how-to/restore.md, for the restore test in CI
# (.github/workflows/chart-install.yml). Each section below is the section of the
# same name in that page. When you change the page, change this script with it.
#
# Differences from the page, because CI has no person to read the output:
#   - It picks the newest snapshot, and checks that the record names this chart.
#   - finish fails when a pod fails, instead of only printing its phase.
#   - It installs the chart from this checkout, with helm install --wait in place
#     of watching the pods.
#   - Nextcloud and Tuwunel are off in CI, so their steps are left out.
#
# Needs NS, RELEASE, REPOSITORY and CHART, and the values files to install with
# as arguments.
set -euo pipefail

: "${NS:?}" "${RELEASE:?}" "${REPOSITORY:?}" "${CHART:?}"
values=()
for f in "$@"; do values+=(-f "$f"); done

echo "::group::Choose a snapshot"
# The backup Secret is created by the workflow, as in step 1 of the page.
kubectl apply -n "$NS" -f - <<EOF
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
kubectl wait pod/restic -n "$NS" --for=condition=Ready --timeout=2m

kubectl exec restic -n "$NS" -- restic snapshots
SNAPSHOT=$(kubectl exec restic -n "$NS" -- restic snapshots --latest 1 --json | jq -r '.[-1].id')
echo "snapshot: $SNAPSHOT"

record=$(kubectl exec restic -n "$NS" -- restic dump "$SNAPSHOT" /backup/opengovmail-backup.txt)
echo "$record"
version=$(awk '$1 == "version:" {print $2; exit}' "$CHART/Chart.yaml")
if ! grep -qx "chart: $version" <<< "$record"; then
  echo "::error::The record of snapshot $SNAPSHOT doesn't name chart $version on its chart: line"
  exit 1
fi
echo "::endgroup::"

echo "::group::Restore the Secrets and install the chart"
for f in $(kubectl exec restic -n "$NS" -- restic ls "$SNAPSHOT" /backup/secrets/manifests | grep '\.json$'); do
  kubectl exec restic -n "$NS" -- restic dump "$SNAPSHOT" "$f" | kubectl create -n "$NS" -f -
done

# The page says not to give the generated secrets, so the chart has to read them
# from the restored Secrets. test/install/values.yaml sets two of them, for the
# first install: clear them.
helm install "$RELEASE" "$CHART" \
  --namespace "$NS" \
  "${values[@]}" \
  --set global.ravenIdp.clientSecret= \
  --set global.ravenIdp.directAuthSecret= \
  --wait \
  --timeout 15m
echo "::endgroup::"

echo "::group::Stop the services"
kubectl patch cronjob "$RELEASE-backup" -n "$NS" -p '{"spec":{"suspend":true}}'
kubectl scale deployment -n "$NS" --replicas=0 \
  "$RELEASE-raven" "$RELEASE-postfix" "$RELEASE-thunderid-deployment"
kubectl scale statefulset -n "$NS" --replicas=0 "$RELEASE-opendkim"
# Step 3 of the page: wait for the pods to go, so nothing has a volume open
# during the restore. Completed hook pods have the same labels, so the phase
# filter leaves them out. Unlike the page, this gives up after 5 minutes.
for _ in $(seq 60); do
  running=$(kubectl get pods -n "$NS" -o name \
    -l 'app.kubernetes.io/name in (raven, postfix, thunderid, opendkim)' \
    --field-selector 'status.phase!=Succeeded,status.phase!=Failed')
  [ -z "$running" ] && break
  sleep 5
done
if [ -n "$running" ]; then
  echo "::error::These pods didn't stop: $running"
  exit 1
fi
kubectl get pods -n "$NS"
echo "::endgroup::"

echo "::group::Restore the volumes"
kubectl apply -n "$NS" -f - <<'EOF'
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

finish() {
  until grep -qE 'Succeeded|Failed' <<< "$(kubectl get pod "$1" -n "$NS" -o jsonpath='{.status.phase}')"; do sleep 5; done
  kubectl logs "$1" -n "$NS" --all-containers
  phase=$(kubectl get pod "$1" -n "$NS" -o jsonpath='{.status.phase}')
  echo "$1: $phase"
  kubectl delete pod "$1" -n "$NS"
  if [ "$phase" != Succeeded ]; then
    echo "::error::$1 failed"
    exit 1
  fi
}

restore_volume() {  # restore_volume <claim> <part of the snapshot> <folder in the volume>
  kubectl apply -n "$NS" -f - <<EOF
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

restore_volume "$RELEASE-raven-data" raven/databases databases
restore_volume "$RELEASE-thunderid-database-pvc" thunderid/databases .
restore_volume "$RELEASE-thunderid-certs-pvc" thunderid/certs .
restore_volume "$RELEASE-thunderid-secrets-pvc" thunderid/secrets .
restore_volume "keys-$RELEASE-opendkim-0" dkim/keys .
echo "::endgroup::"

echo "::group::Restore the buckets"
restore_bucket() {  # restore_bucket <part of the snapshot> <bucket> <Secret with the S3 keys> <S3 host>
  kubectl apply -n "$NS" -f - <<EOF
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

restore_bucket attachments email-attachments "$RELEASE-seaweedfs-s3" seaweedfs-s3
echo "::endgroup::"

echo "::group::Start the services"
kubectl scale deployment -n "$NS" --replicas=1 \
  "$RELEASE-thunderid-deployment" "$RELEASE-raven" "$RELEASE-postfix"
kubectl scale statefulset -n "$NS" --replicas=1 "$RELEASE-opendkim"
for workload in "deployment/$RELEASE-thunderid-deployment" "deployment/$RELEASE-raven" \
    "deployment/$RELEASE-postfix" "statefulset/$RELEASE-opendkim"; do
  kubectl rollout status "$workload" -n "$NS" --timeout=10m
done
kubectl delete pod restic -n "$NS"
kubectl delete configmap opengovmail-restore -n "$NS"
kubectl patch cronjob "$RELEASE-backup" -n "$NS" -p '{"spec":{"suspend":false}}'
kubectl get pods -n "$NS"
echo "::endgroup::"
