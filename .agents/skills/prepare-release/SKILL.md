---
name: prepare-release
description: Prepare an OpenGovMail release pull request (chore(release) prepare vX.Y.Z) by writing the CHANGELOG.md entries for the pull requests merged since the last release, bumping the chart version and appVersion, and pinning the Postfix and OpenDKIM image tags. Use only when a maintainer explicitly asks to prepare a release; never start a release on your own.
---

# Prepare a release

Releases follow [Semantic Versioning](https://semver.org/). The chart version, the chart `appVersion` and the Postfix and OpenDKIM image tags always move together. The full process is in the "Releases" section of [CONTRIBUTING.md](../../../CONTRIBUTING.md). If it disagrees with this skill, CONTRIBUTING.md wins.

Contributors don't edit `CHANGELOG.md` in their pull requests. The release pull request is where the entries get written.

## Steps

1. **List what changed since the last release.** Fetch `upstream` with its tags, find the last release tag, and list the pull requests merged since then:

   ```bash
   git fetch upstream --tags
   PREVIOUS=$(git tag --list 'v*' --sort=-v:refname | grep -v -- - | head -1)
   git log --format='%h %s' "$PREVIOUS"..upstream/main
   ```

   Each squash-merged commit ends with its pull request number, such as `(#491)`. Read each pull request with `gh pr view <number>` to see what users will notice and which issue it closes. Also read any entries already under `[Unreleased]` in `CHANGELOG.md`, since a maintainer may have added some by hand.

2. **Confirm the version with the maintainer.** Propose a version from those changes:
   - **Patch** (`0.6.1` to `0.6.2`): only fixes.
   - **Minor** (`0.6.1` to `0.7.0`): new features.
   - **Major**: breaking changes, once the project reaches 1.0.

   If nothing users would notice has merged, stop and say there is nothing to release.

3. **Branch from an up-to-date `main`:**

   ```bash
   git switch -c release/v<version> upstream/main
   ```

4. **Bump the versions** with the bundled script, run from the repository root:

   ```bash
   .agents/skills/prepare-release/scripts/bump-version.sh <version>
   ```

   It sets `version` and `appVersion` in `charts/opengovmail/Chart.yaml`, and `image.tag` in the `postfix` and `opendkim` subchart `values.yaml` files. Check the result with `git diff`.

5. **Write `CHANGELOG.md`:**
   1. Under `## [Unreleased]`, add a `## [<version>] - <YYYY-MM-DD>` heading with today's date, so any existing entries move under it and `[Unreleased]` is left empty.
   2. Add an entry under the new version for each pull request from step 1 that users will notice, in the `Added`, `Changed`, `Deprecated`, `Removed`, `Fixed` or `Security` group, following [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Say what changed for the user and what they need to do, not how the code changed. End each entry with a link to the issue the pull request closes, or to the pull request if it closes none, as the existing entries do. Leave out pull requests users won't notice, such as `docs:`, `ci:` and `test:` changes, Dependabot updates and internal refactors. Merge entries that repeat a group heading into one group.
   3. Under the new version's `### Changed`, add: ``The postfix (`opengovmail-smtp`) and opendkim (`opengovmail-dkim`) images are pinned to `<version>`.`` Create the `### Changed` group if there isn't one.
   4. If the release has breaking changes, add an `### Upgrading` section with the steps users need to take.
   5. Update the compare links at the bottom of the file:

      ```markdown
      [unreleased]: https://github.com/OpenGovMail/OpenGovMail/compare/v<version>...HEAD
      [<version>]: https://github.com/OpenGovMail/OpenGovMail/compare/v<previous>...v<version>
      ```

6. **Update the supported versions.** For a minor or major release, set the Supported Versions table in `SECURITY.md` to the new version, for example `0.9.x` supported and `< 0.9` not. A patch release leaves it unchanged.

7. **Check the chart** with the commands in the `helm-chart-change` skill, or in the "Check a chart change" section of `AGENTS.md`.

8. **Commit and open the pull request:**

   ```bash
   git commit -am "chore(release): prepare v<version>"
   ```

   Title the pull request `chore(release): prepare v<version>`. List the pull requests you left out of the changelog in its description, so the maintainer can check them.

9. **Stop there.** After the pull request merges, a maintainer tags the merge commit `v<version>` and pushes the tag. The Release workflow then publishes the images and the chart, and creates the GitHub release with the notes from the version's section of `CHANGELOG.md`, followed by a Contributors list it builds from the commits. Don't add contributors to `CHANGELOG.md`, and don't create or push tags yourself.

## Done when

- [ ] `Chart.yaml` `version` and `appVersion` and both image tags show the new version
- [ ] `CHANGELOG.md` has the new version with today's date, an entry for every pull request users will notice since the last release, an empty `[Unreleased]` and updated compare links
- [ ] For a minor or major release, `SECURITY.md` lists the new version as supported
- [ ] The chart checks pass
- [ ] The pull request is titled `chore(release): prepare v<version>` and no tag was pushed
