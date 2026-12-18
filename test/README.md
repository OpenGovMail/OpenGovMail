# Tests

This folder holds the tests that run against an installed OpenGovMail, outside the Helm chart's own `helm test` hooks.

| Folder | What it holds |
|---|---|
| [`install/`](install/) | Files for the kind job in [`.github/workflows/chart-install.yml`](../.github/workflows/chart-install.yml): the test issuer, values and the backup and restore test |
| [`load/`](load/) | The Locust load test for SMTP submission and IMAP. [Run the load test](load/README.md) describes how to use it, and [Run a capacity campaign](load/campaign/README.md) how to measure capacity with it |
| [`security/tls/`](security/tls/) | A script that checks the server's TLS settings with testssl.sh |
