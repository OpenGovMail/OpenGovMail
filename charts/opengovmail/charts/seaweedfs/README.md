# seaweedfs subchart

Single-node [SeaweedFS](https://github.com/seaweedfs/seaweedfs) providing an
S3-compatible API for Raven attachment (blob) storage. Internal only - never
exposed publicly.

## What it creates

- **StatefulSet** running combined `weed server -s3` (master + volume + filer +
  S3 gateway in one process), with a PVC for `/data` via `volumeClaimTemplates`.
  The root filesystem is read-only; SeaweedFS's gRPC sockets and logs go to an
  `emptyDir` at `/tmp`.
- **Service** named `seaweedfs-s3` (stable, from `global.serviceNames.s3`) -
  port `8333` (S3) and `9333` (master, for `weed shell`). Raven reads/writes
  attachments at `http://seaweedfs-s3:8333`.
- **Secret** `<release>-seaweedfs-s3` holding `accessKey`, `secretKey`, and the
  rendered `s3-config.json`. Raven consumes the same Secret so credentials can't
  drift.
- **bucket-init Job** (post-install/upgrade hook) creating the
  `email-attachments` bucket. Idempotent; SeaweedFS also auto-creates on first
  PUT since the identity has `Admin`.

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `replicaCount` | int | `1` | Number of SeaweedFS pods. Keep it at 1: it uses a `ReadWriteOnce` data volume in single-node mode. |
| `image.repository` | string | `chrislusf/seaweedfs` | Image repository |
| `image.tag` | string | chart `appVersion` | Image tag. Empty uses the chart's `appVersion`. |
| `image.pullPolicy` | string | `IfNotPresent` | Image pull policy |
| `imagePullSecrets` | list | `[]` | Secrets for pulling the image from a private registry |
| `nameOverride` | string | `""` | Replaces `seaweedfs` in the names of the chart's resources |
| `fullnameOverride` | string | `""` | Replaces `<release-name>-seaweedfs` in the names of the chart's resources |
| `podAnnotations` | object | `{}` | Annotations added to the pod |
| `podSecurityContext` | object | `fsGroup: 1000`, `RuntimeDefault` seccomp profile | Pod security context. Runs as root by default; see [Run as a non-root user](#run-as-a-non-root-user). |
| `securityContext` | object | Drops all capabilities, disables privilege escalation, read-only root filesystem | Container security context. SeaweedFS writes to its data volume and an `emptyDir` at `/tmp`. |
| `mode` | string | `combined` | Deployment mode. Only `combined` is implemented; see [Deployment mode](#deployment-mode---combined-vs-4-role-split). |
| `service.type` | string | `ClusterIP` | Service type. Keep it `ClusterIP`: SeaweedFS is internal only. |
| `service.s3Port` | int | `8333` | S3 gateway port that Raven uses |
| `service.masterPort` | int | `9333` | Master HTTP port used by the bucket-init Job and `helm test` |
| `service.masterGrpcPort` | int | `19333` | Master gRPC port (`masterPort + 10000`) used by `weed shell` |
| `service.annotations` | object | `{}` | Annotations added to the Service |
| `s3.accessKey` | string | `raven` | S3 access key. Pinned to `secretKey`; see [Credentials](#credentials). |
| `s3.secretKey` | string | `""` | S3 secret key. Empty derives a key from the release name; see [Credentials](#credentials). |
| `s3.bucket` | string | `email-attachments` | S3 bucket name for Raven attachments |
| `s3.region` | string | `us-east-1` | S3 region |
| `s3.identityName` | string | `raven` | Identity name in `s3-config.json` |
| `s3.additionalIdentities` | list | `[]` | Extra S3 identities with their own bucket and credentials |
| `persistence.storageClass` | string | `""` | Storage class of the data volume. Empty uses the cluster's default; see [Storage class](#storage-class). |
| `persistence.accessMode` | string | `ReadWriteOnce` | Access mode of the data volume |
| `persistence.size` | string | `10Gi` | Size of the data volume |
| `persistence.mountPath` | string | `/data` | Where the data volume is mounted |
| `resources` | object | 100m CPU and 256Mi memory requested, 1 CPU and 1Gi memory limit | Container resources |
| `livenessProbe` | object | TCP check of port `s3` | Liveness probe (initial delay 20s, period 30s, timeout 5s, failure threshold 3) |
| `readinessProbe` | object | TCP check of port `s3` | Readiness probe (initial delay 10s, period 10s, timeout 5s, failure threshold 3) |
| `bucketInit.enabled` | bool | `true` | Run a post-install/upgrade Job to create the bucket |
| `nodeSelector` | object | `{}` | Node selector for the pod |
| `tolerations` | list | `[]` | Tolerations for the pod |
| `affinity` | object | `{}` | Affinity rules for the pod |

## Values the OpenGovMail chart sets

The OpenGovMail chart's `values.yaml` sets these values:

| Key | Value | Why |
|-----|-------|-----|
| `seaweedfs.s3.accessKey` | `raven` | Matches the access key that Raven uses |
| `seaweedfs.s3.bucket` | `email-attachments` | Matches the bucket that Raven stores attachments in |
| `seaweedfs.s3.additionalIdentities` | Nextcloud identity | Gives Nextcloud its own bucket and credentials on the same SeaweedFS instance |

## Credentials

`s3.accessKey` is **pinned** (default `raven`) - it binds to `secretKey` inside
`s3-config.json`, so rotating one without the other breaks existing clients.
`s3.secretKey: ""` auto-generates a key once and preserves it across upgrades
(a `lookup` guard reads the existing Secret; `helm.sh/resource-policy: keep`
protects it from deletion). Set `s3.secretKey` explicitly to pin your own.

## Deployment mode - combined vs 4-role split

Default is **combined** mode (one pod). The retired Docker Compose setup used
the **4-role split** (separate master/volume/filer/s3 containers) - that split
is the *proven* config; combined mode is the lazy single-pod path and has known
startup-ordering quirks (filer/master race).

**Fallback trigger - switch to the 4-role split if:**

- the pod crash-loops on startup, or
- S3 / bucket operations fail against combined mode (the bucket-init Job or
  `helm test` keeps failing to reach the cluster).

The split is not implemented yet (`mode` values other than `combined` `fail`
the render). To add it, run the four roles as separate containers in one pod
(or separate StatefulSets) sharing the data PVC:

```text
weed master -ip.bind=0.0.0.0 -port=9333
weed volume -mserver=<master>:9333 -ip.bind=0.0.0.0 -port=8080 -max=10
weed filer -master=<master>:9333 -ip.bind=0.0.0.0
weed s3 -filer=<filer>:8888 -ip.bind=0.0.0.0 -port=8333 -config=/etc/seaweedfs/s3.json
```

## Run as a non-root user

SeaweedFS runs as root by default, so its pod doesn't meet the `restricted`
Pod Security level. A namespace that runs it needs the `baseline` level. The
rest of the pod already meets `restricted`: the container can't gain
privileges, drops all capabilities and uses the `RuntimeDefault` seccomp
profile.

Root stays the default because existing installs have files owned by root on
their data volume. SeaweedFS running as another user can't open them, and stops
at startup with `permission denied`. Kubernetes doesn't change their owner:
`fsGroup` applies only to volume types that support it, and `local-path`
volumes on k3s ignore it.

On a new install, you can run SeaweedFS as the image's `seaweed` user (uid
1000) instead:

```yaml
seaweedfs:
  podSecurityContext:
    runAsUser: 1000
    runAsGroup: 1000
    runAsNonRoot: true
```

Set these before the first install. Don't add them to an existing install:
SeaweedFS can't open the data it wrote as root.

## Storage class

`persistence.storageClass: ""` uses the cluster default. Clusters **without** a
default StorageClass (OpenShift, some k3d setups) must set it, or the PVC stays
`Pending`.
