#!/bin/sh
# Point the remote.test domain at the load generator, in the cluster's CoreDNS.
#
# Postfix then delivers mail for remote.test to outbound_sink.py on the load
# generator, and nothing goes to the internet. Run it where kubectl reaches a
# k3s cluster:
#
#   test/load/remote_test_dns.sh <load generator IP address>
#   test/load/remote_test_dns.sh --remove
#
# It writes the coredns-custom ConfigMap, which k3s's CoreDNS imports and k3s
# doesn't overwrite. It gives remote.test an MX record for sink.remote.test,
# and sink.remote.test an A record with the address. On another cluster, add
# the same server block to CoreDNS's Corefile.
set -eu

name=coredns-custom
key=remote-test.server

if [ "${1:-}" = "--remove" ]; then
  kubectl -n kube-system patch configmap "$name" --type json \
    -p "[{\"op\":\"remove\",\"path\":\"/data/$key\"}]"
  kubectl -n kube-system rollout restart deployment coredns
  exit 0
fi

ip=${1:?Give the load generator IP address, such as 12.34.56.78}
case $ip in
  *[!0-9.]*|"") echo "$ip isn't an IPv4 address" >&2; exit 1 ;;
esac

block="remote.test:53 {
    template IN MX remote.test {
        match ^remote\\.test\\.\$
        answer \"{{ .Name }} 60 IN MX 10 sink.remote.test.\"
        fallthrough
    }
    template IN A remote.test {
        match ^sink\\.remote\\.test\\.\$
        answer \"{{ .Name }} 60 IN A $ip\"
        fallthrough
    }
    template ANY ANY remote.test {
        rcode NXDOMAIN
    }
}"

if kubectl -n kube-system get configmap "$name" >/dev/null 2>&1; then
  kubectl -n kube-system get configmap "$name" -o json \
    | python3 -c 'import json,sys; c=json.load(sys.stdin); c.setdefault("data",{})[sys.argv[1]]=sys.argv[2]; json.dump(c,sys.stdout)' \
      "$key" "$block" \
    | kubectl apply -f -
else
  kubectl -n kube-system create configmap "$name" --from-literal="$key=$block"
fi
kubectl -n kube-system rollout restart deployment coredns
kubectl -n kube-system rollout status deployment coredns
