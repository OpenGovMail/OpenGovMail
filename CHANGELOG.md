# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.8.1] - 2026-12-23

### Changed

- The postfix (`opengovmail-smtp`) and opendkim (`opengovmail-dkim`) images are pinned to `0.8.1`.

### Security

- The metadata service rejects `POST /api/results` with `503 Service Unavailable` when `API_KEY` is not set, instead of accepting the request without authentication. It also compares the API key in constant time, and no longer sends a wildcard `Access-Control-Allow-Origin` header, so web pages on other sites can't call it from a browser. The chart doesn't install the metadata service, so this only affects you if you run the `opengovmail-metadata-service` image yourself ([#609](https://github.com/OpenGovMail/OpenGovMail/issues/609)).

### Upgrading

- If you run the metadata service yourself and receive results on `/api/results`, set `API_KEY` before you upgrade. Without it, the endpoint rejects every request.

## [0.8.0] - 2026-12-22

### Added

- Mail apps find the IMAP and SMTP settings automatically. The chart deploys a stock unprivileged nginx (`nginx/nginx-unprivileged`) that answers Thunderbird autoconfig and Outlook Autodiscover for the domains in `autodiscover.domains`, so there is no image of our own to build or release. It is off by default; set `autodiscover.enabled=true` and point `autoconfig.<domain>` and `autodiscover.<domain>` at the Ingress ([#414](https://github.com/OpenGovMail/OpenGovMail/pull/414), [#569](https://github.com/OpenGovMail/OpenGovMail/issues/569)).
- An optional NetworkPolicy for Valkey, so only the pods you allow can connect to it. It is off by default; set `valkey.networkPolicy.enabled=true` and list the allowed pods in `valkey.networkPolicy.allowedIngressFrom` ([#552](https://github.com/OpenGovMail/OpenGovMail/issues/552)).
- `helm test` checks that Valkey answers and that Unbound resolves names, so a broken Valkey or Unbound shows up before Rspamd or Postfix fails ([#550](https://github.com/OpenGovMail/OpenGovMail/issues/550), [#551](https://github.com/OpenGovMail/OpenGovMail/issues/551)).

### Changed

- Valkey is upgraded from 9.1 to 9.2 ([#592](https://github.com/OpenGovMail/OpenGovMail/pull/592)).
- Rspamd, Valkey and the SeaweedFS bucket job meet the `restricted` Pod Security level. Rspamd and Valkey use the `RuntimeDefault` seccomp profile, so both restart once on upgrade, and the bucket job runs as a non-root user ([#591](https://github.com/OpenGovMail/OpenGovMail/issues/591)).
- The postfix (`opengovmail-smtp`) and opendkim (`opengovmail-dkim`) images are pinned to `0.8.0`.

### Fixed

- Users on other Matrix servers can join rooms on your homeserver when federation is on. Tuwunel is upgraded from v2.0.0 to v2.1.1, and its ThunderID sign-in callback moves to `/_tuwunel/sso/callback/<client ID>`. The chart updates the registration on upgrade ([#581](https://github.com/OpenGovMail/OpenGovMail/issues/581)).
- Postfix no longer tries to reach Rspamd when Rspamd is off, which is the default. Before, every SMTP session failed to connect to `rspamd:11332` and logged a warning ([#583](https://github.com/OpenGovMail/OpenGovMail/issues/583)).

### Security

- The `opengovmail-smtp` and `opengovmail-dkim` images are rebuilt with the Debian security updates for glibc (CVE-2026-136270) and shadow (CVE-2026-150246), and in `opengovmail-dkim` for Unbound's library (CVE-2026-129515). Both have `yq` v4.55.1, built with a Go release that fixes six vulnerabilities in Go and `golang.org/x/net` ([#601](https://github.com/OpenGovMail/OpenGovMail/issues/601)).
- The `opengovmail-metadata-service` image is rebuilt with the Alpine security updates for BusyBox and OpenSSL, and with a Go release that fixes the same Go vulnerabilities.

### Upgrading

- If you run Rspamd, set `global.rspamd.enabled: true` next to `rspamd.enabled: true` before you upgrade. Postfix reads `global.rspamd.enabled` to send mail through Rspamd, and `helm upgrade` fails with a message if the two differ. If you leave Rspamd off, you don't need to change anything.

## [0.7.0] - 2026-12-07

### Added

- `nextcloudDeps.claims.groups: ouId` puts each Nextcloud user in a group for their ThunderID organization unit ([#504](https://github.com/OpenGovMail/OpenGovMail/issues/504)).
- `PRIVACY.md`, a privacy and data protection statement, and an acceptable-use section in `SECURITY.md` ([#460](https://github.com/OpenGovMail/OpenGovMail/issues/460)).
- The CI signs every image it publishes from `main` and from release tags with cosign keyless signing, and attaches an SBOM and full build provenance. [Verify the OpenGovMail images](docs/how-to/verify-images.md) shows how to check them ([#442](https://github.com/OpenGovMail/OpenGovMail/issues/442)).
- Each release publishes the chart to `oci://ghcr.io/opengovmail/charts/opengovmail`, with the ThunderID and Nextcloud charts in it. The installation, quickstart and upgrade guides install from it with `--version`, so you no longer clone the repository or run `helm dependency build` ([#440](https://github.com/OpenGovMail/OpenGovMail/issues/440)).
- Scheduled backups to S3-compatible storage with restic, off by default. Each run sends one encrypted snapshot of the mailboxes and attachments, ThunderID's data, the DKIM keys, the Secrets the chart generates, and Nextcloud and Tuwunel when they're on. Set `backup.enabled`, `backup.repository` and `backup.existingSecret`, and create the bucket first. [Backups](docs/concepts/backups.md) explains what a run copies. Until Raven sets a busy timeout ([OpenGovMail/raven#337](https://github.com/OpenGovMail/raven/issues/337)), a delivery that arrives while its mailbox is copied can fail ([#475](https://github.com/OpenGovMail/OpenGovMail/issues/475), [#476](https://github.com/OpenGovMail/OpenGovMail/issues/476), [#477](https://github.com/OpenGovMail/OpenGovMail/issues/477), [#478](https://github.com/OpenGovMail/OpenGovMail/issues/478)).

### Changed

- Unbound runs as a non-root user with every capability dropped, using the maintained `klutchell/unbound:1.26.2` image instead of the unmaintained `mvance/unbound:latest`. The pod sets the safe sysctl `net.ipv4.ip_unprivileged_port_start=53`, so Unbound still listens on port 53. A custom `unbound.configuration` that sets `chroot`, `username` or paths under `/opt/unbound` needs updating, and `unbound.configuration` can no longer be empty ([#428](https://github.com/OpenGovMail/OpenGovMail/issues/428)).
- Valkey replaces Redis. In your values, rename `redis` to `valkey`, `rspamd.dependencies.redis` to `rspamd.dependencies.valkey` and `nextcloudDeps.redis` to `nextcloudDeps.valkey`. Valkey starts on a new volume, so Rspamd's learned Bayes data starts empty, and the old `data-<release>-redis-0` PVC has to be deleted by hand ([#459](https://github.com/OpenGovMail/OpenGovMail/issues/459)).
- OpenDKIM, SeaweedFS, Raven, Postfix and ThunderID run with a read-only root filesystem, and the Postfix and Raven pods use the `RuntimeDefault` seccomp profile. What they write goes to their volumes or to new `emptyDir` volumes. Postfix gets a `prepare-dirs` init container that sets up its folders ([#483](https://github.com/OpenGovMail/OpenGovMail/issues/483)).
- ThunderID reads the direct auth secret from the Raven Secret (`opengovmail-raven-idp`) instead of from its ConfigMap, where anyone who could read ConfigMaps could see it. Set only `global.ravenIdp.directAuthSecret`, and only on a first install. You no longer pass `thunderid.configuration.server.security.directAuthSecret`, on install or on upgrade. Passing the same value as before still works ([#484](https://github.com/OpenGovMail/OpenGovMail/issues/484)).
- Postfix still starts as root, because Postfix can't run any other way, but root in its container keeps only the capabilities Postfix needs (`CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETUID`, `SETGID`, `SYS_CHROOT` and `NET_BIND_SERVICE`), and privilege escalation is off ([#485](https://github.com/OpenGovMail/OpenGovMail/issues/485)).
- With Tuwunel on, its pod gets a small `backup-trigger` sidecar and `shareProcessNamespace`, and its config runs a database backup on `SIGUSR2`, so Tuwunel restarts once on upgrade. If you don't back up Tuwunel, `tuwunel.backup.trigger.enabled: false` leaves the sidecar out ([#478](https://github.com/OpenGovMail/OpenGovMail/issues/478)).
- The postfix (`opengovmail-smtp`) and opendkim (`opengovmail-dkim`) images are pinned to `0.7.0`.

### Removed

- The Docker Compose setup: the Compose files, the config generators in `services/config-scripts/`, `conf/opengovmail.yaml` and the scripts in `scripts/`. Install with the Helm chart ([#455](https://github.com/OpenGovMail/OpenGovMail/issues/455)).
- The `opengovmail-certbot` image. The chart gets certificates from cert-manager ([#455](https://github.com/OpenGovMail/OpenGovMail/issues/455)).

### Fixed

- The `opengovmail-smtp` and `opengovmail-dkim` images install Debian security updates when they're built, so they no longer ship with known vulnerabilities in Kerberos, the MariaDB client, zlib and zstd ([#482](https://github.com/OpenGovMail/OpenGovMail/issues/482)).
- `helm test` for OpenDKIM connects to the `opendkim` Service. It used the release-prefixed name, which no Service has, so the test always failed ([#453](https://github.com/OpenGovMail/OpenGovMail/pull/453)).
- A fresh install with the bundled ThunderID and a Let's Encrypt certificate no longer hangs until Helm times out. The chart issues ThunderID's `thunderid-tls` certificate before ThunderID's setup job runs ([#417](https://github.com/OpenGovMail/OpenGovMail/pull/417)).

### Security

- The Talk TURN server uses coturn 4.19.2, up from 4.18.0. coturn 4.19.0 and 4.19.1 fix several security problems in STUN and TURN message handling. The Nextcloud and Tuwunel OIDC register jobs run on `python:3.15-alpine`, up from `python:3.12-alpine` ([#457](https://github.com/OpenGovMail/OpenGovMail/pull/457)).

## [0.6.1] - 2026-11-17

### Added

- `nextcloudDeps.claims` names the ThunderID attributes Nextcloud reads for the display name, the email address and the other profile fields. An install whose user types name them differently, such as `full_name` or `external_email`, can now register Nextcloud. The defaults are the previous fixed names, so nothing changes without it ([#411](https://github.com/OpenGovMail/OpenGovMail/pull/411)).

### Changed

- The postfix (`opengovmail-smtp`) and opendkim (`opengovmail-dkim`) images are pinned to `0.6.1`.

## [0.6.0] - 2026-11-17

### Added

- Shared calendars over CalDAV. ThunderID groups sync into Nextcloud, invitations go out through Postfix, and `docs/Calendar-Client-Setup.md` covers the clients ([#406](https://github.com/OpenGovMail/OpenGovMail/pull/406)).
- Shared drives. Nextcloud stores files in SeaweedFS, and the groupfolders app adds drives owned by a group. `docs/Files-Client-Setup.md` covers the clients ([#362](https://github.com/OpenGovMail/OpenGovMail/pull/362), [#407](https://github.com/OpenGovMail/OpenGovMail/pull/407)).
- Document editing in Collabora ([#407](https://github.com/OpenGovMail/OpenGovMail/pull/407)).
- Online meetings in Nextcloud Talk, with a coturn TURN server so calls work behind NAT and strict firewalls ([#409](https://github.com/OpenGovMail/OpenGovMail/pull/409)).
- The SeaweedFS chart takes extra S3 identities, each scoped to its own bucket ([#362](https://github.com/OpenGovMail/OpenGovMail/pull/362)).

### Changed

- The postfix (`opengovmail-smtp`) and opendkim (`opengovmail-dkim`) images are pinned to `0.6.0`.
- Nextcloud sends mail through a plain relay port on a new `postfix-relay` Service. An exposed Postfix Service must keep `postfix.service.externalTrafficPolicy: Local`, the default, or the chart won't render ([#406](https://github.com/OpenGovMail/OpenGovMail/pull/406)).
- With Nextcloud enabled, Collabora is on by default. Set `nextcloud.collabora.ingress.hosts`, `ingress.tls`, `collabora.server_name` and `collabora.aliasgroups`, and add a DNS record for its host, as `values-example.yaml` shows. The chart won't render without them. Set `nextcloud.collabora.enabled=false` to leave editing off ([#407](https://github.com/OpenGovMail/OpenGovMail/pull/407)).
- With Nextcloud enabled, files are stored in SeaweedFS. On an existing install, files already on the Nextcloud volume become invisible to Nextcloud: move them first, or set `nextcloud.nextcloud.objectStore.s3.enabled=false`. Calendars and contacts are in the database and unaffected. Size the SeaweedFS volume for users' files; the default is 10Gi ([#407](https://github.com/OpenGovMail/OpenGovMail/pull/407)).
- With Nextcloud enabled, the TURN server for Talk runs on the node's network. Open 3478/udp, 3478/tcp and 49160-49200/udp on the node's firewall, and make sure Nextcloud's host resolves to that node, or set `nextcloudDeps.turn.host`. Set `nextcloudDeps.turn.enabled=false` to leave it off ([#409](https://github.com/OpenGovMail/OpenGovMail/pull/409)).

### Fixed

- OpenDKIM signs outgoing mail ([#405](https://github.com/OpenGovMail/OpenGovMail/pull/405)).
- Tuwunel calls work through a MatrixRTC backend. It is off by default and needs `tuwunel.matrixRtc.enabled`, a DNS record and two open ports; see the Calls section of `charts/tuwunel/README.md` ([#404](https://github.com/OpenGovMail/OpenGovMail/pull/404)).
- The Tuwunel README describes what `allowedUserTypes` does ([#408](https://github.com/OpenGovMail/OpenGovMail/pull/408)).

## [0.5.1]

Raven v0.9.1, whose mail domains come from a per-OU mapping in raven.yaml (`raven.organizationUnitDomains`), and the groundwork for Nextcloud's collaboration apps.

## What's Changed
* feat(charts): add Nextcloud groundwork for the collaboration apps by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/400
* fix(charts): configure raven v0.9.1's organization_unit_domains by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/401

### Upgrading

* With an external ThunderID, set `raven.organizationUnitDomains` to every organization unit that receives mail, keyed by OU ID, main domain first. The chart won't render without it. With the bundled ThunderID, the default maps its default OU to `global.domain`.
* Raven is pinned to `v0.9.1` instead of the floating `dev` tag.


**Full Changelog**: https://github.com/OpenGovMail/OpenGovMail/compare/v0.5.0...v0.5.1

## [0.5.0]

Tuwunel Matrix homeserver with ThunderID sign-in, ThunderID 1.0.2, fixes to the rspamd, unbound and postfix charts, and HTTP server timeouts and request body limits for the metadata service.

## What's Changed
* Update status of Professional Role-Based Identity to Completed by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/365
* docs: link README badges and add Slack badge by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/385
* feat(charts): bump thunderid to 1.0.2 by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/386
* fix(metadata-service): add HTTP server timeouts and request body limits by @Dushmilan in https://github.com/OpenGovMail/OpenGovMail/pull/380
* fix(charts): apply rspamd webui.password to the controller worker by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/394
* fix(charts): mount unbound's configuration and default it to a recursive resolver by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/393
* fix(charts): honour rspamd modules.antivirus.enabled by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/395
* fix(charts): use real rspamd option names in worker-proxy.inc by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/396
* fix(charts): let postfix reach the rspamd milter through its NetworkPolicy by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/392
* feat(charts): add Tuwunel Matrix homeserver with ThunderID sign-in by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/397


**Full Changelog**: https://github.com/OpenGovMail/OpenGovMail/compare/v0.4.0...v0.5.0

## [0.4.0]

Helm charts for every service, the Silver to OpenGovMail rename, ThunderID 1.0.1 with support for an external ThunderID, Nextcloud with ThunderID single sign-on, and versioned images built on release tags. This release moves from `v.X.Y.Z` tags to `vX.Y.Z`.

## What's Changed
* Update project status of features in README by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/308
* Add Thunder API Consumer Contract Guide for Silver by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/316
* 309 task add email application setup step in thunder by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/312
* Add example Thunderbird extension for OAuth2 authentication by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/311
* Create Helm subchart for OpenDKIM service with configuration and templates by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/320
* Add Helm subchart for cert-manager to manage TLS certificates by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/325
* Upgrade Thunder to version 0.32.0 and update configuration for console application by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/328
* Disable SMTP VRFY and EXPN commands for security by @manupawickramasinghe in https://github.com/OpenGovMail/OpenGovMail/pull/332
* #333 Update gen-postfix-conf.sh and replace hardcoded Thunder credentials  by @manupawickramasinghe in https://github.com/OpenGovMail/OpenGovMail/pull/334
* #63 Standardize Docker Compose service names by @prdai in https://github.com/OpenGovMail/OpenGovMail/pull/337
* docs: remove unused conf/users.yaml and update Adding users to Thunder flow (#338) by @prdai in https://github.com/OpenGovMail/OpenGovMail/pull/339
* 322 task create helm subchart for rspamd service by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/324
* Feat/postfix charts by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/342
* feat(charts): add Thunder identity server via umbrella dependency by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/344
* Feat/raven seaweed charts (#343) by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/345
* chore: docs by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/346
* Wip/silver charts by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/347
* Rename Silver → OpenGovMail across the codebase by @saknarajapakshe in https://github.com/OpenGovMail/OpenGovMail/pull/352
* fix: update references from Silver to OpenGovMail in configuration files by @saknarajapakshe in https://github.com/OpenGovMail/OpenGovMail/pull/360
* fix: fail fast on missing/unparseable domain config in OpenDKIM and Postfix entrypoints by @Dushmilan in https://github.com/OpenGovMail/OpenGovMail/pull/361
* docs(charts): fix Thunder admin credentials instructions in README by @saknarajapakshe in https://github.com/OpenGovMail/OpenGovMail/pull/359
* feat(charts): migrate to thunderid 1.0.1 with a raven service account by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/358
* metadata-service: validate PUSH_INTERVAL_SECONDS and parse ENABLE_PUS… by @ruchitasingla in https://github.com/OpenGovMail/OpenGovMail/pull/377
* chore(docker): update and pin service base images by @Dushmilan in https://github.com/OpenGovMail/OpenGovMail/pull/378
* feat(charts): add Nextcloud with ThunderID single sign-on by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/372
* feat(charts): support an external ThunderID via global.thunder.url by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/381
* feat: build versioned images on release tags and pin chart images by @maneesha-xyz in https://github.com/OpenGovMail/OpenGovMail/pull/382


**Full Changelog**: https://github.com/OpenGovMail/OpenGovMail/compare/v.0.3.0...v0.4.0

## [0.3.0]

Multi-domain support, improved configuration handling, group address validation, Thunder upgrade to 0.27.0, and removal of legacy socketmap/Thunder integration.

## What's Changed
* feat: enhance setup scripts for multi-domain support and improve configuration handling by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/301
* feat: add support for group address validation in user-exists map and implement group validation logic by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/302
* feat: upgrade Thunder image version to 0.27.0 in Docker Compose by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/303
* Refactor: Remove socketmap handler and thunder integration by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/305


**Full Changelog**: https://github.com/OpenGovMail/OpenGovMail/compare/v.0.2.1...v.0.3.0

## [0.2.1]

This release focuses on making improvements to the observability of OpenGovMail.

## What's Changed
### Added
* Update thunder idp to latest version to support admin initiated user registration via url flow by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/265
* Move observability services into mail stack and update configur… by @maneeshaxyz in https://github.com/OpenGovMail/OpenGovMail/pull/264
* Add Grafana domain update functionality in gen-observability script by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/275

### Removed
* Remove Change Password UI by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/267

### Fixed
* Fix observability bugs by @maneeshaxyz in https://github.com/OpenGovMail/OpenGovMail/pull/270
* Fixed the issue of not saving the attachments in the blob storage. by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/268
* Fix observability port issue by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/273
* Loki not working correctly issue resolved. by @maneeshaxyz in https://github.com/OpenGovMail/OpenGovMail/pull/277
* Secure the rspamd web UI dashboard by @Aravinda-HWK in https://github.com/OpenGovMail/OpenGovMail/pull/279

**Full Changelog**: https://github.com/OpenGovMail/OpenGovMail/compare/v.0.2.0...v.0.2.1

## [0.2.0] - Raven Integration and Platform Hardening

This release introduces Raven-based mail architecture, major security and
observability improvements, and stronger operational tooling.

### Added

- Raven delivery integration and related configuration updates
  (`#120`, `#121`, `#123`).
- Change password Web UI and backend services (`#201`, `#203`, `#206`, `#207`).
- Load testing suite, utilities, and CI jobs (`#211`, `#213`, `#215`, `#229`,
  `#230`, `#232`, `#234`).
- Observability stack with Prometheus, Loki, Promtail, and Grafana dashboards
  (`#173`, `#174`, `#178`, `#181`, `#183`, `#184`, `#186`, `#188`, `#190`,
  `#198`).
- Smart attachment/blob storage support (`#238`).
- Docker cleanup and service control scripting improvements (`#121`, `#133`).

### Changed

- Replaced Dovecot-based authentication and retrieval flows with Raven services
  and database-backed transport (`#138`, `#141`, `#152`).
- Migrated service configuration layout and script paths toward `conf/` and YAML
  driven generation (`#129`, `#137`).
- Improved container build/push workflows and integrated image scanning
  refinements (`#131`, `#144`).
- Enhanced multi-domain certificate/domain handling and DKIM script workflows
  (`#157`, `#158`).
- Removed Unix socket usage from core OpenGovMail services (`#236`).

### Fixed

- Resolved ClamAV daily refresh OOM issues (`#143`).
- Removed OCSP stapling configuration that caused compatibility issues (`#168`).
- Corrected detect-changes workflow repository filtering (`#217`).
- Fixed multiple script/config path issues in setup and documentation (`#129`,
  `#137`, `#246`).
- Fixed warning output in Docker containers (`#242`).

### Security

- Increased TLS hardening and added automated TLS security tests (`#166`).
- Removed unnecessary exposed ports for internal services, including SeaweedFS
  hardening (`#141`, `#243`).
- Added centralized ClamAV signature distribution and service cleanup (`#241`,
  `#245`).
- Removed encrypted password exposure in rspamd-related flow (`#176`).

### Documentation

- Expanded and improved README content, badges, and release docs (`#159`, `#225`,
  `#226`, `#234`, `#247`, `#248`).
- Refined contribution and repository guidance docs (`#160`, `#161`).

### Full Changelog

https://github.com/OpenGovMail/OpenGovMail/compare/v0.1.0...v0.2.0

## [0.1.0] - First Stable OpenGovMail M1 Release

This release saves a stable working version of OpenGovMail M1 before integrating
Raven into the repository.

### Added

- Initial Dockerized OpenGovMail M1 services and SMTP host-to-container delivery
  testing (`#16`, `#17`, `#27`).
- Initial API/Web UI setup and operation scripts for running the mail server
  (`#18`, `#31`, `#32`).
- Bootstrap/init automation and user-facing tooling, including user listing and
  quota controls (`#28`, `#29`, `#44`, `#48`).
- Load testing support and related tooling (`#42`).
- Dynamic virtual user provisioning with POP3 support (`#61`, `#65`, `#66`).
- Repository collaboration templates for issues and pull requests (`#68`,
  `#69`).

### Changed

- Consolidated container layout, improved environment defaults, and completed
  service cleanup/hardening (`#21`, `#22`, `#64`, `#75`, `#83`).
- Migrated service configuration toward YAML-driven flows and parsing (`#38`,
  `#39`, `#40`).
- Refactored Thunder endpoints and restricted external access to Thunder IDP
  (`#45`, `#47`, `#58`).
- Updated runtime/logging behavior for Docker compatibility and merged long-lived
  branches to stabilize the release line (`#57`, `#81`, `#85`).
- Expanded and refined project documentation (`#19`, `#30`, `#34`, `#35`,
  `#36`, `#37`, `#55`, `#56`).

### Fixed

- Fixed user initialization and add-user script behavior (`#41`, `#43`).
- Fixed LMTP mail receiving flow and other release-blocking defects (`#78`,
  `#79`).

### Full Changelog

https://github.com/OpenGovMail/OpenGovMail/releases/tag/v0.1.0

[unreleased]: https://github.com/OpenGovMail/OpenGovMail/compare/v0.8.1...HEAD
[0.8.1]: https://github.com/OpenGovMail/OpenGovMail/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/OpenGovMail/OpenGovMail/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/OpenGovMail/OpenGovMail/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/OpenGovMail/OpenGovMail/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/OpenGovMail/OpenGovMail/compare/v0.5.1...v0.6.0
