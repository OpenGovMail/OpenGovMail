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

# The record says which copies this snapshot holds and when each was made,
# so a restore pairs the databases with the bucket copied after them.
{
  echo "release: $RELEASE"
  echo "namespace: $NAMESPACE"
  echo "chart: $CHART_VERSION"
  echo "sent: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "copies:"
  for f in /backup/*/COPIED_AT; do
    [ -e "$f" ] || continue
    echo "  $(basename "$(dirname "$f")"): $(cat "$f")"
  done
} > /backup/opengovmail-backup.txt

log "sending the snapshot"
restic backup --host "$RELEASE" --tag opengovmail /backup || fail "restic backup"

log "pruning old snapshots"
restic forget --host "$RELEASE" --tag opengovmail --prune \
  --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" --keep-monthly "$KEEP_MONTHLY" \
  || fail "restic forget --prune"

log "done"
