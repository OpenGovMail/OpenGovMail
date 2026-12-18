#!/usr/bin/env bash
# First-boot setup of the server under test for the capacity campaign.
#
# Run it as root on a fresh Debian or Ubuntu amd64 server, from a checkout of
# the repository at the version to test:
#
#   test/load/campaign/setup_server.sh --loadgen 12.34.56.78 [--domain example.com]
#       [--namespace opengovmail] [--release opengovmail]
#
# --loadgen is the load generator's address as this server sees it, on the
# private network if there is one. The script installs pinned k3s, Helm and
# cert-manager, a private CA, and the chart from this checkout with values.yaml.
# On a server that already runs k3s or cert-manager, it keeps them and records
# their versions instead. Put the test in its own --namespace and --release
# there, and stop anything else that uses ports 25, 587, 143, 993 or 8090.
# It points remote.test at the load generator and the domain at ThunderID in
# CoreDNS, so no real domain or public DNS is needed. Running it again is safe:
# it skips what's already installed and upgrades the chart.
#
# At the end it leaves what the load generator needs in
# /var/lib/opengovmail-loadtest/loadgen: the CA certificate, the DKIM key and
# the ThunderID client secret.
set -euo pipefail

K3S_VERSION=v1.36.7+k3s1
HELM_VERSION=v3.22.2
CERT_MANAGER_VERSION=v1.20.0
NAMESPACE=opengovmail
RELEASE=opengovmail
STATE=/var/lib/opengovmail-loadtest

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
chart=$repo/charts/opengovmail
domain=example.com
loadgen=

usage() { sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
step() { printf '\n==> %s\n' "$*"; }
die() { echo "setup_server.sh: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case $1 in
    --loadgen) loadgen=${2:?}; shift 2 ;;
    --domain) domain=${2:?}; shift 2 ;;
    --namespace) NAMESPACE=${2:?}; shift 2 ;;
    --release) RELEASE=${2:?}; shift 2 ;;
    -h|--help) usage ;;
    *) echo "Unknown option $1" >&2; usage 1 ;;
  esac
done
[ -n "$loadgen" ] || usage 1
case $loadgen in *[!0-9.]*) die "--loadgen must be an IPv4 address, not $loadgen" ;; esac
case $domain in *[!a-z0-9.-]*|"") die "--domain must be a hostname such as example.com" ;; esac
case $NAMESPACE$RELEASE in *[!a-z0-9-]*) die "--namespace and --release must be lowercase names" ;; esac
[ "$(id -u)" -eq 0 ] || die "run it as root"

step "Installing packages"
if command -v apt-get >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -y -q curl rsync python3 chrony openssl git ca-certificates
fi
for cmd in curl rsync python3 chronyc openssl git; do
  command -v "$cmd" >/dev/null || die "$cmd isn't installed"
done

if command -v k3s >/dev/null; then
  step "Keeping the k3s that's installed: $(k3s --version | head -1)"
else
  step "Installing k3s $K3S_VERSION"
  curl -sfL "https://raw.githubusercontent.com/k3s-io/k3s/${K3S_VERSION}/install.sh" \
    | INSTALL_K3S_VERSION="$K3S_VERSION" sh -
fi
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
for _ in $(seq 60); do kubectl get nodes >/dev/null 2>&1 && break; sleep 5; done
kubectl wait --for=condition=Ready node --all --timeout=300s

step "Installing Helm $HELM_VERSION"
if ! command -v helm >/dev/null || ! grep -qF "$HELM_VERSION" <<<"$(helm version --short)"; then
  curl -fsSL "https://raw.githubusercontent.com/helm/helm/${HELM_VERSION}/scripts/get-helm-3" \
    | DESIRED_VERSION="$HELM_VERSION" bash
fi

if kubectl get crd certificates.cert-manager.io >/dev/null 2>&1 \
    && ! helm status cert-manager -n cert-manager >/dev/null 2>&1; then
  step "Keeping the cert-manager that's installed: $(kubectl get deploy cert-manager -n cert-manager \
    -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null)"
  kubectl wait deploy --all -n cert-manager --for=condition=Available --timeout=300s
else
  step "Installing cert-manager $CERT_MANAGER_VERSION"
  helm upgrade --install cert-manager oci://quay.io/jetstack/charts/cert-manager \
    --version "$CERT_MANAGER_VERSION" --namespace cert-manager --create-namespace \
    --set crds.enabled=true --wait
fi
step "Creating the load test CA"
kubectl apply -f "$here/issuer.yaml"
kubectl wait certificate/loadtest-ca -n cert-manager --for=condition=Ready --timeout=300s

step "Pointing $domain at ThunderID and remote.test at $loadgen in CoreDNS"
# Raven reaches ThunderID at https://$domain:8090. With a real domain that's
# the node itself; here CoreDNS answers it with the ThunderID Service, as in CI.
override="rewrite name exact $domain thunder-lb.$NAMESPACE.svc.cluster.local"
if kubectl -n kube-system get configmap coredns-custom >/dev/null 2>&1; then
  kubectl -n kube-system get configmap coredns-custom -o json \
    | python3 -c 'import json,sys; c=json.load(sys.stdin); c.setdefault("data",{})[sys.argv[1]]=sys.argv[2]; json.dump(c,sys.stdout)' \
      loadtest-domain.override "$override" \
    | kubectl apply -f -
else
  kubectl -n kube-system create configmap coredns-custom --from-literal="loadtest-domain.override=$override"
fi
sh "$repo/test/load/remote_test_dns.sh" "$loadgen"

step "Installing the chart from $repo"
install -d -m 700 "$STATE"
if [ ! -f "$STATE/secrets.env" ]; then
  umask 077
  printf 'CLIENT_SECRET=%s\nDIRECT_AUTH_SECRET=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" \
    > "$STATE/secrets.env"
  umask 022
fi
# shellcheck disable=SC1091 # written just above
. "$STATE/secrets.env"
helm repo add nextcloud https://nextcloud.github.io/helm/ >/dev/null 2>&1 || true
helm dependency build "$chart"
args=(
  -f "$chart/values-example.yaml" -f "$here/values.yaml"
  --set "global.domain=$domain"
  --set "thunderid.configuration.server.publicUrl=https://$domain:8090"
  --set "thunderid.configuration.gateClient.hostname=$domain"
  --set "postfix.clientLimits.exceptions[0]=$loadgen/32"
  --set "global.ravenIdp.clientSecret=$CLIENT_SECRET"
  --set "global.ravenIdp.directAuthSecret=$DIRECT_AUTH_SECRET"
)
# Without the exemption, Postfix refuses the load generator after 10
# connections a minute, and the campaign measures that limit.
rendered=$(helm template "$RELEASE" "$chart" "${args[@]}")
if ! grep -qF "smtpd_client_event_limit_exceptions = \$mynetworks, $loadgen/32" <<<"$rendered"; then
  die "this chart can't exempt the load generator from Postfix's client limits (postfix.clientLimits.exceptions)"
fi
helm upgrade --install "$RELEASE" "$chart" --namespace "$NAMESPACE" --create-namespace \
  "${args[@]}" --wait --timeout 20m

step "Collecting what the load generator needs"
bundle=$STATE/loadgen
install -d -m 700 "$bundle"
kubectl get secret loadtest-ca -n cert-manager -o jsonpath='{.data.ca\.crt}' | base64 -d > "$bundle/ca.pem"
for _ in $(seq 60); do
  kubectl exec -n "$NAMESPACE" "$RELEASE-opendkim-0" -- cat "/etc/dkimkeys/$domain/mail.txt" \
    > "$bundle/dkim.txt" 2>/dev/null && break
  sleep 5
done
[ -s "$bundle/dkim.txt" ] || die "OpenDKIM didn't make a key for $domain"
(umask 077; printf 'DOMAIN=%s\nTHUNDER_CLIENT_SECRET=%s\n' "$domain" "$CLIENT_SECRET" > "$bundle/loadgen.env")

kubectl get pods -n "$NAMESPACE"
cat <<EOF

The server is ready. Next, on the load generator, as README.md describes:

  1. Copy $bundle from this server.
  2. Run test/load/campaign/setup_loadgen.sh --server <this server's address> --bundle <the copy>.
  3. Create the users and seed the mailboxes.
  4. Then, here: cd $here && python3 server.py -n $NAMESPACE snapshot
EOF
