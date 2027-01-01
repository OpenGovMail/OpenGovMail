# Contributing to OpenGovMail

## Welcome

Thank you for wanting to contribute to OpenGovMail. Contributions of any size are welcome: bug reports, documentation fixes, chart changes and new features.

If OpenGovMail is useful to you, star [the repository](https://github.com/OpenGovMail/OpenGovMail) on GitHub. It helps other people find the project.

## OpenGovMail overview

OpenGovMail is a self-hosted email and collaboration platform, installed with one Helm chart on Kubernetes. [Overview of the architecture](docs/concepts/architecture.md) explains the parts. This repository holds:

| Path | What it holds |
|---|---|
| `charts/opengovmail/` | The Helm chart and its subcharts |
| `services/smtp/`, `services/dkim/` | Dockerfiles for the Postfix and OpenDKIM images |
| `infra/` | Cluster setup applied once, such as the certificate issuers |
| `docs/` | Documentation |
| `website/` | The documentation website, built from `docs/` with Docusaurus |

Raven, the mail store, lives in its own repository, [OpenGovMail/raven](https://github.com/OpenGovMail/raven).

## Ground rules

- Follow the [code of conduct](CODE_OF_CONDUCT.md).
- Report security problems privately, as [SECURITY.md](SECURITY.md) describes, not in a public issue.
- Discuss large changes in an issue before writing the code.

## Community engagement

- Ask questions and talk to the maintainers in the [OpenGovMail Matrix room](https://matrix.to/#/#opengovmail:mail.opensource.lk).
- Track work in [GitHub issues](https://github.com/OpenGovMail/OpenGovMail/issues).

## Share ideas

Open an issue with the feature template. Say what problem it solves and who it's for.

## Before you start

- Every pull request is linked to an issue, so everyone can see who is working on what. If there is no issue for your change, open one first.
- Look for an existing issue. The [good first issues](https://github.com/OpenGovMail/OpenGovMail/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22) are a good place to begin.
- If nobody is assigned, comment on the issue to say you're working on it.

## Environment setup

You need [Git](https://git-scm.com/), [Helm](https://helm.sh/docs/intro/install/) and [Docker](https://docs.docker.com/engine/install/). To run your changes end to end you also need an amd64 test server with OpenGovMail installed.

[Run your own build](docs/how-to/run-local-build.md) shows how to check chart changes on your own machine and run them on a test server.

### Coding agents

If you use an AI coding agent, such as Claude Code, Cursor, GitHub Copilot or Codex, it reads the project instructions in [AGENTS.md](AGENTS.md) and the skills in `.agents/skills/`. You review and answer for everything it writes, as for your own code.

On Windows, Claude Code finds the skills through the `.claude/skills` symlink. Turn on Developer Mode and run `git config --global core.symlinks true` before you clone, or Git checks the symlink out as a plain text file.

### Troubleshoot

[Troubleshooting](docs/troubleshooting.md) covers the problems people hit most often when installing.

## Best practices

- Keep each pull request to one change.
- Put deployment-specific settings, such as domains and hostnames, in values files, not in the chart's defaults.
- Every subchart has a `values.yaml` with safe defaults, its templates, and a `README.md`.
- Update the documentation in the same pull request as the change it describes.

## Content style guide

Documentation follows the [documentation style guide](docs/style-guide.md) and the templates it lists.

CI checks pull requests that change Markdown: markdownlint for formatting, lychee for links and Vale for the style guide's preferred terms. Vale only warns. Run the same checks before you push:

```bash
npx markdownlint-cli2 "**/*.md"
lychee --config lychee.toml './**/*.md'
vale .
```

The settings are in `.markdownlint-cli2.yaml`, `lychee.toml` and `.vale.ini`.

The documentation website is built from `docs/` with [Docusaurus](https://docusaurus.io/), and published to GitHub Pages when a change to `docs/` or `website/` merges. A page that you add to `docs/` shows up on the site without other changes. To preview the site, install [Node.js](https://nodejs.org/) 20 or later and run:

```bash
cd website
npm ci
npm start
```

The site opens at `http://localhost:3000/OpenGovMail/` and reloads when you save a page. `npm run build` builds it the way CI does, and fails on a link to a page that doesn't exist.

## Contribution workflow

### Fork and clone

1. Fork [OpenGovMail/OpenGovMail](https://github.com/OpenGovMail/OpenGovMail) on GitHub.
2. Clone your fork and add this repository as `upstream`:

   ```bash
   git clone https://github.com/<you>/OpenGovMail.git
   cd OpenGovMail
   git remote add upstream https://github.com/OpenGovMail/OpenGovMail.git
   ```

### Report issues and bugs

Open an issue with the bug template. Include the chart version, what you ran, what you expected and what happened, with logs from `kubectl logs`.

### Issue management

Maintainers label and assign issues. Comment on an issue to ask for it, and link your pull request to it with `Closes #<number>`.

### Branch creation

Create a branch from an up-to-date `main`, named after the issue:

```bash
git switch main
git switch -c 123-short-description
```

### Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/): a type, an optional scope, and a short summary.

```text
feat(charts): add Nextcloud Talk with a coturn TURN server
fix(charts): make OpenDKIM sign outgoing mail
docs: document the Helm install
```

Keep the message to a subject line and a line or two of body. Put the details in the pull request.

### Sign your commits

`main` accepts only signed commits, so sign every commit in your pull request. GitHub marks an unsigned commit "Unverified". Sign your commits before you ask for a review. Commits you make in the GitHub web UI, such as an applied review suggestion, are signed already.

To set up signing with an SSH or GPG key, follow [Signing commits](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits) in the GitHub documentation.

### Pull requests

1. Open a draft pull request early, so maintainers can follow along and help.
2. Give it a Conventional Commit title, and fill in the pull request template, including how you tested the change. Link the issue in the description with `Closes #<number>`, `Fixes #<number>` or `Part of #<number>`.
3. Don't edit [CHANGELOG.md](CHANGELOG.md). The maintainer who prepares the next release writes the entries from the merged pull requests. If users will notice your change, say what changes for them, and anything they need to do, in the pull request description.
4. Mark it ready for review when CI passes.

The Pull Request workflow checks the title and the linked issue, and its failure message says what to fix. The types it allows are `feat`, `fix`, `docs`, `refactor`, `perf`, `test`, `build`, `ci`, `chore` and `revert`. A scope is optional. The scopes it allows are listed in [.github/workflows/pull-request.yml](.github/workflows/pull-request.yml). The check runs the workflow from `main`, so a scope that you add to the list works after that change merges. Dependabot and `chore(release)` pull requests don't need an issue.

A maintainer reviews it, may ask for changes, and merges it into `main`. If a pull request has waited a while without a response, ask in the Matrix room.

### Keeping your fork up to date

Bring your `main` and your branch up to date with `upstream`:

```bash
git fetch upstream
git switch main
git merge --ff-only upstream/main
git push origin main

git switch my-feature
git rebase main
git push --force-with-lease
```

### Running a patched version downstream

If you run OpenGovMail with changes of your own:

- Put settings in your own values file rather than editing the chart. Values files carry over between releases unchanged.
- Keep chart or image changes on a branch in your fork, and rebase it onto each release tag:

  ```bash
  git fetch upstream --tags
  git switch my-patches
  git rebase v<new-version>
  ```

- Build and run patched images as [Run your own build](docs/how-to/run-local-build.md) describes.

### Contributing a patch upstream

A downstream patch that fixes a bug or would help other installs belongs upstream, so you no longer need to carry it. Rebase it onto `upstream/main`, remove anything specific to your install, and open a pull request as above.

### Releases

Releases follow [Semantic Versioning](https://semver.org/). The chart version and the Postfix and OpenDKIM image tags move together. A maintainer prepares each release in a pull request titled `chore(release): prepare v<version>` that:

1. Adds the new version to [CHANGELOG.md](CHANGELOG.md), with an entry for each pull request merged since the last release that users will notice, and updates the compare links.
2. Sets `version` and `appVersion` in [charts/opengovmail/Chart.yaml](charts/opengovmail/Chart.yaml).
3. Pins `image.tag` in the Postfix and OpenDKIM subcharts to the new version.
4. For a minor or major release, updates the Supported Versions table in [SECURITY.md](SECURITY.md) to the new version.

After it merges, the maintainer tags the merge commit `v<version>` and pushes the tag. The tag starts the Release workflow, which:

1. Reads the `## [<version>]` section of `CHANGELOG.md`. If there is no such section, the workflow stops and publishes nothing.
2. At the same time:
   - Builds and publishes the images.
   - Packages the chart, with the ThunderID and Nextcloud charts in it, and pushes it to `oci://ghcr.io/opengovmail/charts/opengovmail`. If the chart `version` doesn't match the tag, this step fails and pushes nothing.
3. Creates the GitHub release, with that changelog section as its notes, after the images and the chart are published. A tag with a suffix, such as `v1.0.0-rc.1`, becomes a pre-release.

The release notes end with a Contributors list: the GitHub users who authored a commit since the previous release, without bots. The workflow builds it from the commits, so nobody writes names in `CHANGELOG.md`. Pre-release tags don't count as a previous release, so `v1.0.0` credits everyone since `v0.9.0`. If the list can't be built, the release goes ahead without it.

If a job fails for a passing reason, such as a network error, re-run the failed jobs. If the fix needs a new commit, delete the tag, then tag the fixed commit and push the tag again.

The first time the chart is published, a maintainer sets the `charts/opengovmail` package on GitHub to public, so users can install it without signing in.

A release with breaking changes says so in the changelog, with the steps users need to upgrade.

### Vulnerabilities in images

CI scans every image it builds with Trivy, on pull requests too. A CRITICAL vulnerability that has a fix fails the build, and the image isn't pushed. Every Monday, the Build and Push Docker Images workflow rebuilds `latest` without the layer cache, so it picks up fixed Debian packages. Release tags and manual runs also build without the cache. Later on Monday, the Trivy Image Scan workflow also rescans the published `latest` image and the newest release of each image, and lists what it finds in the Security tab, under Code scanning.

When a scan finds a vulnerability:

1. Rebuild the image on a fixed base. Update the `FROM` tag in the Dockerfile if the fix is in a newer base image. Rebuilding also picks up fixed Debian and Alpine packages.
2. If the newest release is affected, a maintainer publishes a patch release, as [Releases](#releases) describes, so users can upgrade to a fixed image.
3. If the vulnerability can't affect OpenGovMail, or has no fix yet, accept it in `.trivyignore`, with the reason, the issue that accepted it and an expiry date.

To report a vulnerability in OpenGovMail's own code, follow [SECURITY.md](SECURITY.md) instead of opening an issue.

### Dependency updates

Every Monday, Dependabot opens pull requests that update the GitHub Actions in the workflows, the base images of the Dockerfiles under `services/`, the Nextcloud and ThunderID charts, and the npm packages of the documentation website. Minor and patch updates come grouped, one pull request for each kind. Major updates come one at a time. Dependabot waits a week after a release before it proposes it. Security updates come when a fix is published.

Review a Dependabot pull request like any other. Check that CI passes and read the release notes, especially for a major update or a chart update.

### Text formats

Documentation is Markdown, and diagrams are [Mermaid](https://mermaid.js.org/) blocks inside it, so GitHub renders them.
