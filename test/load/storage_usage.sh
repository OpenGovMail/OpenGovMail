#!/bin/sh
# Print how much storage Raven's databases and SeaweedFS use, as one line of JSON.
#
# Run it where kubectl reaches the cluster, after seed_mailboxes.py, so the
# report can say how much data the load test used:
#
#   test/load/storage_usage.sh [namespace]    (default namespace: opengovmail)
#
# Sizes are in KiB, from du in the pods. SeaweedFS holds the attachments, plus
# its own metadata and any other buckets.
set -eu

ns=${1:-opengovmail}

pod() {
  kubectl -n "$ns" get pod -l "app.kubernetes.io/name=$1" \
    --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}'
}

kib() {
  kubectl -n "$ns" exec "$1" -c "$2" -- du -sk "$3" | cut -f1
}

raven=$(pod raven)
seaweedfs=$(pod seaweedfs)
[ -n "$raven" ] || { echo "No running Raven pod in namespace $ns" >&2; exit 1; }
[ -n "$seaweedfs" ] || { echo "No running SeaweedFS pod in namespace $ns" >&2; exit 1; }

printf '{"time":"%s","namespace":"%s","raven_databases_kib":%s,"seaweedfs_data_kib":%s}\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$ns" \
  "$(kib "$raven" raven /app/data/databases)" \
  "$(kib "$seaweedfs" seaweedfs /data)"
