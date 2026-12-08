# Upgrade OpenGovMail

## Overview

This procedure changes an OpenGovMail installation to a new chart version. Use the same procedure to apply a change in your values file. The two use `helm upgrade`.

## Before you start

- Read the entries in [CHANGELOG.md](../../CHANGELOG.md) between your version and the new version. If a release has breaking changes, its entry gives the necessary steps.
- Get your values file and the password of the ThunderID administrator.
- Before an upgrade to a new major version, take a backup and make sure that it completes. [Back up OpenGovMail](back-up.md#start-a-backup-by-hand) tells you how to start one by hand.
- If you installed from a copy of the repository, you can upgrade from the published chart. Helm keeps the same release.

## Upgrade

1. Find the new version on the [releases page](https://github.com/OpenGovMail/OpenGovMail/releases), for example `0.7.0`. In the commands below, replace `<version>` with this number. Do not include the `v`. To apply only a change in your values file, use the version that you have now. `helm list -n opengovmail` shows it.
2. Do the upgrade:

   ```bash
   helm upgrade opengovmail oci://ghcr.io/opengovmail/charts/opengovmail \
     --version <version> \
     -f ~/my-values.yaml \
     --set-string global.thunderAdmin.password='<your-admin-password>' \
     --namespace opengovmail
   ```

   Do not give `global.ravenIdp.clientSecret` or `global.ravenIdp.directAuthSecret`. The Raven Secret keeps the values that are in the cluster, and ThunderID reads the direct auth secret from it. If you give a different client secret, the upgrade stops.

3. Make sure that the pods show `Running` or `Completed`:

   ```bash
   kubectl get pods -n opengovmail
   ```

You can put the secrets in a second values file. Then you do not type them again. Do not commit this file. Give it to Helm with a second `-f` option.

## Roll back

If the new version does not operate correctly, return to the previous revision:

```bash
helm history opengovmail -n opengovmail
helm rollback opengovmail <revision> -n opengovmail
```

A rollback restores the Kubernetes resources. It does not restore data. To bring back data from a backup, follow [Restore OpenGovMail](restore.md).

## See also

- [Installation guide](../installation-guide.md)
- [Back up OpenGovMail](back-up.md)
- [Restore OpenGovMail](restore.md)
- [CHANGELOG.md](../../CHANGELOG.md)
- [Troubleshooting](../troubleshooting.md)
