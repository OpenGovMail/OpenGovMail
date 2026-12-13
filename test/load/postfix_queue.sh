#!/bin/sh
# Print the number of messages in each Postfix queue, as CSV, every few seconds.
#
# Run it where kubectl reaches the cluster, alongside a load test:
#
#   test/load/postfix_queue.sh [namespace] [seconds] > results/postfix-queue.csv
#
# The defaults are namespace opengovmail and every 5 seconds. Stop it with
# Ctrl-C. A queue that keeps growing means Postfix can't deliver as fast as
# mail arrives. The columns are the Unix time and the incoming, active,
# deferred and hold queues.
set -eu

ns=${1:-opengovmail}
every=${2:-5}

pod=$(kubectl -n "$ns" get pod -l app.kubernetes.io/name=postfix \
  --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}')
[ -n "$pod" ] || { echo "No running Postfix pod in namespace $ns" >&2; exit 1; }

echo "time,incoming,active,deferred,hold"
while true; do
  counts=$(kubectl -n "$ns" exec "$pod" -c postfix -- sh -c '
    spool=$(postconf -h queue_directory)
    for q in incoming active deferred hold; do
      printf ",%s" "$(find "$spool/$q" -type f 2>/dev/null | wc -l)"
    done') || counts=",,,,"
  echo "$(date +%s)$counts"
  sleep "$every"
done
