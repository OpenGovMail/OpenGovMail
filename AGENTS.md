# AGENTS.md

Instructions for AI coding agents working in this repository. People should start with [CONTRIBUTING.md](CONTRIBUTING.md), which this file summarizes and defers to.

## Project overview

OpenGovMail is a self-hosted email and collaboration platform, installed with one Helm chart on Kubernetes. The chart brings together Postfix, OpenDKIM, Rspamd, Unbound, Valkey, SeaweedFS, Raven (the mail store), Tuwunel (Matrix chat), Nextcloud (calendars, files and Talk) and ThunderID (the identity provider).

Raven lives in its own repository, [OpenGovMail/raven](https://github.com/OpenGovMail/raven). Changes to the mail store belong there, not here.

[Overview of the architecture](docs/concepts/architecture.md) explains how the parts fit together.

## Repository layout

| Path | What it holds |
|---|---|
| `charts/opengovmail/` | The umbrella Helm chart: `Chart.yaml`, `values.yaml`, `values-example.yaml` and templates |
| `charts/opengovmail/charts/<name>/` | Local subcharts (opendkim, postfix, valkey, unbound, rspamd, seaweedfs, raven, tuwunel) |
| `services/smtp/`, `services/dkim/`, `services/metadata-service/` | Dockerfiles for the images CI publishes |
| `infra/` | Cluster setup applied once, such as the cert-manager issuers |
| `docs/` | Documentation, organized by topic type (see [docs/style-guide.md](docs/style-guide.md)) |
| `website/` | The Docusaurus documentation website built from `docs/`: settings, landing page, theme and pinned packages |
| `test/` | Load and security tests |
| `.github/workflows/` | CI: chart lint and render, image builds, Dockerfile linting (Hadolint), chart publishing, GitHub releases, pull request title and issue checks, Trivy scans, docs lint and link checks, and the documentation website build and publish |

Nextcloud and ThunderID are pulled in as remote chart dependencies. The `.tgz` files and `Chart.lock` under `charts/opengovmail/` are build output and are not committed.

## Check a chart change

Run the same checks as CI ([.github/workflows/helm-chart.yml](.github/workflows/helm-chart.yml)) before you call a chart change done. The `--set` flags are placeholders for secrets a first install requires.

```bash
CHART=charts/opengovmail
SECRETS="--set global.ravenIdp.clientSecret=ci --set global.ravenIdp.directAuthSecret=ci"

helm repo add nextcloud https://nextcloud.github.io/helm/
helm dependency build "$CHART"
helm lint "$CHART" -f "$CHART/values-example.yaml" $SECRETS
helm template ci "$CHART" -f "$CHART/values-example.yaml" $SECRETS > /dev/null
helm template ci "$CHART" --set global.domain=example.com --set backup.enabled=false $SECRETS > /dev/null
```

All three must pass. To see what a change renders, drop `> /dev/null` and compare the output before and after.

Running a change end to end needs an amd64 test server. [Run your own build](docs/how-to/run-local-build.md) describes it. Don't assume you have access to one; say what you couldn't test.

## Chart conventions

- Put deployment-specific settings, such as domains and hostnames, in values files. Chart defaults stay generic and safe.
- Every subchart has a `values.yaml` with safe defaults, its templates and a `README.md`. When you add or change a value, document it in that README and, for user-facing values, in [docs/reference/helm-values.md](docs/reference/helm-values.md).
- Use `example.com` for domains and `12.34.56.78` for IP addresses in defaults, examples and docs.
- Never commit secrets. Values that hold secrets are set at install time, never given a real default.

## Documentation

- Follow [docs/style-guide.md](docs/style-guide.md). It builds on the Google developer documentation style guide and lists preferred terms (for example, "ThunderID", not "Thunder").
- Each page follows one topic type: concept, how-to, reference or troubleshooting. Add new pages to [docs/README.md](docs/README.md).
- Helm on Kubernetes is the only supported install method. Don't document other ways to install.
- Write in the second person and present tense, use sentence case for headings, and don't use em dashes.
- Diagrams are Mermaid blocks inside Markdown.
- Update the docs in the same pull request as the change they describe.

## Commits and pull requests

- **Every pull request is linked to an issue.** Before you start a change, find its issue and check nobody else is working on it. If there is no issue, propose one. Follow the `open-pull-request` skill.
- Use [Conventional Commits](https://www.conventionalcommits.org/): `type(scope): summary`, for example `feat(charts): add Nextcloud Talk with a coturn TURN server` or `docs: document the Helm install`. Keep the body to a line or two.
- Sign every commit. `main` accepts only signed commits, and "Sign your commits" in [CONTRIBUTING.md](CONTRIBUTING.md) links to how to set it up. Don't turn signing off with `--no-gpg-sign` or `-c commit.gpgsign=false`.
- Name branches after the issue: `<issue-number>-short-description`.
- CI checks that the pull request title is a Conventional Commit with an allowed type and scope, and that the description links an issue. The allowed scopes are in [.github/workflows/pull-request.yml](.github/workflows/pull-request.yml).
- Keep each pull request to one change, fill in [the pull request template](.github/pull_request_template.md) and link the issue with `Closes #<number>`.
- Don't edit [CHANGELOG.md](CHANGELOG.md) in a pull request. The maintainer who prepares a release writes the entries from the pull requests merged since the last release. Describe what users will notice in the pull request description instead.

## Releases

Releases follow Semantic Versioning and are prepared by a maintainer. Don't start one unless a maintainer asks. The steps are in the "Releases" section of [CONTRIBUTING.md](CONTRIBUTING.md): the chart `version` and `appVersion` and the Postfix and OpenDKIM image tags move together, in a pull request titled `chore(release): prepare v<version>`.

## Skills

Step-by-step workflows for common tasks live in `.agents/skills/<name>/SKILL.md`, following the [Agent Skills specification](https://agentskills.io/specification). `.claude/skills` is a symlink to the same folder, for Claude Code. Use the matching skill when a task fits one:

| Skill | Use it to |
|---|---|
| `helm-chart-change` | Change the chart or a subchart and check it the way CI does |
| `add-subchart` | Add a new service as a local subchart |
| `write-docs` | Write or edit documentation following the style guide |
| `test-on-server` | Prepare the commands to try a change on a contributor's test server |
| `open-pull-request` | Find or open the issue for a change, claim it, and open a pull request linked to it |
| `prepare-release` | Prepare a release pull request, only when a maintainer asks |

When you add or rename a skill, update this table. CI validates every skill with `skills-ref` ([.github/workflows/agent-skills.yml](.github/workflows/agent-skills.yml)).

## Security

- Report vulnerabilities privately, as [SECURITY.md](SECURITY.md) describes. Don't put them in issues, pull requests or commit messages.
- Don't include real domains, IP addresses, hostnames, credentials or personal data in code, docs, tests or commit messages.
- Mail delivery depends on TLS, DKIM, SPF and DMARC. Call out any change that touches them in the pull request.
