#!/bin/sh
set -eu

log() { echo "backup: $*"; }
fail() { echo "backup: FAILED: $*" >&2; exit 1; }

log "opening repository $RESTIC_REPOSITORY"
rc=0
restic cat config > /dev/null || rc=$?
case $rc in
  0) log "repository is ready" ;;
  10)
    log "repository does not exist, initializing it"
    restic init || fail "could not initialize the repository. Check backup.repository and the S3 access keys."
    ;;
  12) fail "wrong RESTIC_PASSWORD for this repository" ;;
  *) fail "could not open the repository (restic exit code $rc). Check backup.repository, that its bucket exists, the S3 access keys and the network." ;;
esac

cat > /backup/opengovmail-backup.txt <<RECORD
release: $RELEASE
namespace: $NAMESPACE
chart: $CHART_VERSION
started: $(date -u +%Y-%m-%dT%H:%M:%SZ)
RECORD

for step in /scripts/step-*.sh; do
  [ -e "$step" ] || continue
  name=$(basename "$step" .sh)
  log "running $name"
  sh "$step" /backup || fail "$name"
done

log "sending the snapshot"
restic backup --host "$RELEASE" --tag opengovmail /backup || fail "restic backup"

log "pruning old snapshots"
restic forget --host "$RELEASE" --tag opengovmail --prune \
  --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" --keep-monthly "$KEEP_MONTHLY" \
  || fail "restic forget --prune"

log "done"
