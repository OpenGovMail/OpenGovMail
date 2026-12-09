# Saves each named Secret as a JSON manifest that kubectl apply restores,
# reading it from the Kubernetes API with the backup ServiceAccount's token.
import datetime, json, os, pathlib, ssl, sys, urllib.error, urllib.request

os.umask(0o027)
api = "https://kubernetes.default.svc"
creds = pathlib.Path("/var/run/secrets/backup")
namespace = os.environ["NAMESPACE"]
dst = pathlib.Path(sys.argv[1])
dst.mkdir(parents=True)

context = ssl.create_default_context(cafile=str(creds / "ca.crt"))
token = (creds / "token").read_text().strip()
# Fields the API server sets, which a restore must not carry.
dropped = {"kubectl.kubernetes.io/last-applied-configuration"}

for name in sys.argv[2:]:
    req = urllib.request.Request(
        f"{api}/api/v1/namespaces/{namespace}/secrets/{name}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, context=context, timeout=30) as resp:
            secret = json.load(resp)
    except urllib.error.HTTPError as e:
        sys.exit(f"backup: FAILED: could not read the Secret {name}: HTTP {e.code} {e.reason}")
    except OSError as e:
        sys.exit(f"backup: FAILED: could not reach the Kubernetes API for the Secret {name}: {e}")
    meta = secret["metadata"]
    manifest = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {
            "name": meta["name"],
            "labels": meta.get("labels", {}),
            "annotations": {k: v for k, v in meta.get("annotations", {}).items() if k not in dropped},
        },
        "type": secret.get("type", "Opaque"),
        "data": secret.get("data", {}),
    }
    if secret.get("immutable"):
        manifest["immutable"] = True
    (dst / f"{name}.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")

(dst.parent / "COPIED_AT").write_text(
    datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
print(f"backup: saved {len(sys.argv) - 2} Secrets")
