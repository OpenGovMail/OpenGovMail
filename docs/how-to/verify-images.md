# Verify the OpenGovMail images

## Overview

This procedure makes sure that an OpenGovMail image comes from the OpenGovMail build and that nobody changed it after the build. Do it before you install or upgrade, for example when your organization must check the software that it runs.

The CI signs each image that it publishes, with [cosign](https://docs.sigstore.dev/cosign/) keyless signing. The signature is not made with a key that a person keeps. It has a certificate that names the GitHub workflow and the branch or tag that built the image. Each image also has an SBOM, which lists the packages in the image, and a provenance record, which tells how the image was built.

These images are signed:

| Image | Used by |
|---|---|
| `ghcr.io/opengovmail/opengovmail-smtp` | The Postfix subchart |
| `ghcr.io/opengovmail/opengovmail-dkim` | The OpenDKIM subchart |
| `ghcr.io/opengovmail/opengovmail-certbot` | Not used by the chart |
| `ghcr.io/opengovmail/opengovmail-metadata-service` | Not used by the chart |

Images that are built after chart release 0.6.1 are signed. Earlier images have no signature. The other images that the chart uses, for example Raven, ThunderID and Nextcloud, come from their own projects. This procedure does not verify them.

## Before you start

- Install [cosign](https://docs.sigstore.dev/cosign/system_config/installation/) 3 or later.
- To show the SBOM and the provenance, install Docker with the `buildx` plugin.
- Get the version of the release, for example `0.7.0`. In the commands below, replace `<version>` with this number. Do not include the `v`.

## Verify the signature

1. Verify the image of a release. This example verifies the Postfix image. For a different image, change `opengovmail-smtp`:

   ```bash
   cosign verify ghcr.io/opengovmail/opengovmail-smtp:<version> \
     --certificate-identity https://github.com/OpenGovMail/OpenGovMail/.github/workflows/build-and-push-images.yml@refs/tags/v<version> \
     --certificate-oidc-issuer https://token.actions.githubusercontent.com
   ```

2. Make sure that the command shows `The cosign claims were validated` and `The code-signing certificate was verified using trusted certificate authority certificates`. If the command shows `no signatures found` or `none of the expected identities matched`, do not use the image.

The two options give the identity that the certificate must have:

| Option | Value | Meaning |
|---|---|---|
| `--certificate-identity` | `https://github.com/OpenGovMail/OpenGovMail/.github/workflows/build-and-push-images.yml@refs/tags/v<version>` | The workflow that built the image, and the release tag that it built |
| `--certificate-oidc-issuer` | `https://token.actions.githubusercontent.com` | GitHub Actions, which gave the identity to the workflow |

The `main`, `latest` and `main-<commit>` images come from the `main` branch. To verify one of them, use `@refs/heads/main` at the end of the identity in place of `@refs/tags/v<version>`.

## Show the SBOM and the provenance

The signature covers the image index. The SBOM and the provenance are a part of this index. Thus, a valid signature also verifies them.

1. Show the SBOM:

   ```bash
   docker buildx imagetools inspect ghcr.io/opengovmail/opengovmail-smtp:<version> \
     --format '{{ json .SBOM }}'
   ```

2. Show the provenance:

   ```bash
   docker buildx imagetools inspect ghcr.io/opengovmail/opengovmail-smtp:<version> \
     --format '{{ json .Provenance }}'
   ```

   The provenance gives the Git commit, the Dockerfile and the build arguments of the image.

## Use the digest that you verified

A tag can move to a different image. A digest cannot. To install the image that you verified, set the digest in your values file:

1. Show the digest of the image. The command uses `jq`:

   ```bash
   docker buildx imagetools inspect ghcr.io/opengovmail/opengovmail-smtp:<version> \
     --format '{{ json .Manifest }}' | jq -r .digest
   ```

2. In your values file, set `image.tag` of the subchart to `<version>@<digest>`. For example, for Postfix:

   ```yaml
   postfix:
     image:
       tag: "0.7.0@sha256:<digest>"
   ```

## See also

- [Installation guide](../installation-guide.md)
- [Upgrade OpenGovMail](upgrade.md)
- [Sigstore documentation about verification](https://docs.sigstore.dev/cosign/verifying/verify/)
