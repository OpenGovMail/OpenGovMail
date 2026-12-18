#!/usr/bin/env bash
# First-boot setup of the load generator for the capacity campaign.
#
# Run it as root on a fresh Debian or Ubuntu machine with Python 3.12 or later,
# from a checkout of the repository at the same version as the server's:
#
#   test/load/campaign/setup_loadgen.sh --server 12.34.56.78 --bundle <folder>
#
# --server is the server's address, on the private network if there is one.
# --bundle is a copy of /var/lib/opengovmail-loadtest/loadgen from the server,
# which setup_server.sh made. The script installs the load test's pinned
# dependencies, points the mail server's names at the server in /etc/hosts,
# and starts the outbound sink as a service on port 25, with STARTTLS and the
# server's DKIM key. Running it again is safe.
set -euo pipefail

STATE=/var/lib/opengovmail-loadtest

here=$(cd "$(dirname "$0")" && pwd)
load=$(cd "$here/.." && pwd)
server=
bundle=

usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
step() { printf '\n==> %s\n' "$*"; }
die() { echo "setup_loadgen.sh: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case $1 in
    --server) server=${2:?}; shift 2 ;;
    --bundle) bundle=${2:?}; shift 2 ;;
    -h|--help) usage ;;
    *) echo "Unknown option $1" >&2; usage 1 ;;
  esac
done
[ -n "$server" ] && [ -n "$bundle" ] || usage 1
case $server in *[!0-9.]*) die "--server must be an IPv4 address, not $server" ;; esac
for f in ca.pem dkim.txt loadgen.env; do
  [ -s "$bundle/$f" ] || die "$bundle/$f is missing. Copy the folder setup_server.sh made."
done
[ "$(id -u)" -eq 0 ] || die "run it as root"
domain=$(sed -n 's/^DOMAIN=//p' "$bundle/loadgen.env")
case $domain in *[!a-z0-9.-]*|"") die "$bundle/loadgen.env has no valid DOMAIN" ;; esac

step "Installing packages"
if command -v apt-get >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -y -q python3 python3-venv chrony openssl git ca-certificates
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' \
  || die "the load test needs Python 3.12 or later, and this is $(python3 --version)"

step "Installing the load test's pinned dependencies"
[ -x "$load/.venv/bin/python" ] || python3 -m venv "$load/.venv"
"$load/.venv/bin/pip" install -q --require-hashes -r "$load/requirements.txt"

step "Copying the CA certificate, the DKIM key and the client secret to test_data"
install -d -m 700 "$load/test_data"
install -m 644 "$bundle/ca.pem" "$load/test_data/ca.pem"
install -m 644 "$bundle/dkim.txt" "$load/test_data/dkim.txt"
install -m 600 "$bundle/loadgen.env" "$load/test_data/loadgen.env"

step "Pointing mail.$domain and $domain at $server in /etc/hosts"
sed -i '/# opengovmail-loadtest$/d' /etc/hosts
echo "$server mail.$domain $domain # opengovmail-loadtest" >> /etc/hosts

step "Starting the outbound sink on port 25"
install -d -m 755 "$STATE/sink"
if [ ! -f "$STATE/sink/key.pem" ]; then
  # Postfix doesn't check other servers' certificates, so a self-signed one works.
  openssl req -x509 -newkey rsa:2048 -nodes -days 90 -subj /CN=sink.remote.test \
    -keyout "$STATE/sink/key.pem" -out "$STATE/sink/cert.pem" 2>/dev/null
fi
cat > /etc/systemd/system/opengovmail-sink.service <<EOF
[Unit]
Description=OpenGovMail load test outbound sink for remote.test
After=network-online.target

[Service]
WorkingDirectory=$load
ExecStart=$load/.venv/bin/python $load/outbound_sink.py --port 25 --log $STATE/sink/arrivals.csv --dkim-key $load/test_data/dkim.txt --tls-cert $STATE/sink/cert.pem --tls-key $STATE/sink/key.pem
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable opengovmail-sink.service
systemctl restart opengovmail-sink.service
for _ in $(seq 30); do [ -f "$STATE/sink/arrivals.csv" ] && break; sleep 1; done
[ -f "$STATE/sink/arrivals.csv" ] || die "the sink didn't start: journalctl -u opengovmail-sink"

step "Checking the server"
python3 - "$server" <<'EOF' || die "can't reach the server on every port. Check its firewall."
import socket, sys
bad = []
for port in (25, 587, 993, 8090):
    try:
        socket.create_connection((sys.argv[1], port), timeout=5).close()
    except OSError as e:
        bad.append(f"{port}: {e}")
if bad:
    print("Can't connect to " + ", ".join(bad), file=sys.stderr)
    sys.exit(1)
EOF
chronyc tracking | grep -E '^(Reference ID|System time)' || true

cat <<EOF

The load generator is ready. Next, as README.md describes: create the users,
seed the mailboxes, take the snapshot on the server, then run the campaign.
EOF
