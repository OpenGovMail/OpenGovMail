# Run a capacity campaign

A capacity campaign measures the highest load one OpenGovMail installation sustains while it meets every service level objective, with 95% confidence intervals. The scripts in this folder set up the two machines, run the load test from the same starting state every time, record resource use, judge each run, and search for each scenario's capacity. They work on any provider that gives you two Debian or Ubuntu machines.

The phase 1 matrix, `matrix-phase1.toml`, measures the core mail functions on a 4 vCPU / 16 GB server with Rspamd off. It runs unattended for about a day.

The load test itself, the settings and the statistics are described in [the load test README](../README.md).

## What you need

- **The server under test:** an amd64 machine with 4 vCPUs and 16 GB of memory, a fresh Debian or Ubuntu, and nothing else running on it. The published images are for amd64 only.
- **The load generator:** a second machine with at least 1 vCPU and 4 GB of memory, Python 3.12 or later, in the same data centre.
- **A private network between them,** with a round trip under 5 ms. Some providers block port 25 on public addresses, and a private network keeps the test traffic off the internet.
- **Open ports:** from the load generator to the server on 25, 587, 993 and 8090, and from the server to the load generator on 25.
- **SSH from the load generator to the server as `root`,** with a key and no password. The campaign resets the server over SSH before each run.

You don't need a domain, DNS records or Let's Encrypt. The server uses `example.com` with a private CA, and the load generator finds it through `/etc/hosts`.

## Set up the server

1. On the server, as `root`, clone the repository and check out the version to test:

   ```bash
   git clone https://github.com/OpenGovMail/OpenGovMail.git
   cd OpenGovMail
   git checkout <version>
   ```

2. Run the first-boot setup with the load generator's private address:

   ```bash
   test/load/campaign/setup_server.sh --loadgen 12.34.56.78
   ```

   It installs pinned versions of k3s, Helm and cert-manager, then:

   - creates a private CA as the `loadtest-ca` ClusterIssuer, from `issuer.yaml`
   - points `example.com` at ThunderID and `remote.test` at the load generator in CoreDNS, so Raven reaches ThunderID and Postfix delivers mail for `remote.test` to the outbound sink without public DNS
   - installs the chart from this checkout with `values-example.yaml` and `values.yaml`, with the load generator exempt from Postfix's client limits
   - saves the CA certificate, the DKIM public key and the ThunderID client secret in `/var/lib/opengovmail-loadtest/loadgen` for the load generator

   Running it again is safe. The secrets it generates stay in `/var/lib/opengovmail-loadtest/secrets.env`.

   On a server that already runs k3s or cert-manager, the script keeps them and records their versions. Put the test in its own namespace with `--namespace loadtest --release loadtest`, give `run.py`, `search.py` and `campaign.py` the same `--namespace`, and stop everything else that uses ports 25, 587, 143, 993 or 8090 first. Anything else still running on the server takes CPU and memory from the results.

`values.yaml` lists every way the installation differs from `values-example.yaml`: the private CA, no Nextcloud, Tuwunel, autodiscovery or backups, and Rspamd off. With Rspamd off, nothing looks up public DNS blocklists, which would block the server for sending them thousands of queries, and whose latency would end up in the results.

## Set up the load generator

1. Copy the folder `setup_server.sh` made from the server:

   ```bash
   scp -r root@12.34.56.78:/var/lib/opengovmail-loadtest/loadgen /root/loadgen
   ```

2. Clone the repository at the same version as the server, then run the first-boot setup with the server's private address:

   ```bash
   git clone https://github.com/OpenGovMail/OpenGovMail.git
   cd OpenGovMail
   git checkout <version>
   test/load/campaign/setup_loadgen.sh --server 12.34.56.78 --bundle /root/loadgen
   ```

   It installs the load test's pinned dependencies in `test/load/.venv`, copies the CA certificate and the DKIM key to `test/load/test_data`, adds `mail.example.com` and `example.com` to `/etc/hosts`, starts the outbound sink as the `opengovmail-sink` service on port 25, and checks that it can reach the server's ports.

## Prepare the data

Do these steps once. Every run then starts from a copy of the result.

1. On the load generator, create the test users and seed their mailboxes, as steps 2 and 3 of [Set up](../README.md#set-up) describe:

   ```bash
   cd test/load
   . .venv/bin/activate
   . test_data/loadgen.env
   export LOAD_TEST_CA_FILE=test_data/ca.pem
   LOAD_TEST_THUNDER_CLIENT_SECRET=$THUNDER_CLIENT_SECRET python3 provision_users.py --count 1000 --domain example.com
   python3 seed_mailboxes.py --host mail.example.com --messages 200 --seed 1
   ```

2. On the server, record the data size and take the snapshot:

   ```bash
   cd OpenGovMail
   test/load/storage_usage.sh opengovmail
   cd test/load/campaign
   python3 server.py snapshot
   ```

   The snapshot stops every workload in the namespace, copies every volume to `/var/lib/opengovmail-loadtest/snapshot`, and starts them again. It needs k3s's default local-path storage, where each volume is a folder on the node.

## Check the machines

Before the campaign, check that neither machine distorts the results:

- **CPU steal:** on each machine, keep the CPU busy for 10 minutes and check that the mean steal stays under 5%. Steal depends on the physical host, so a machine with more needs to move.
- **Round trip:** `ping` from the load generator to the server stays under 5 ms.
- **Headroom:** once the first scenario's capacity is known, check in its runs' `run.json` that the load generator's CPU stayed well under 70%. Its limit must be at least 1.5 times the server's capacity, or add a second load generator.

## Run the campaign

On the load generator, from this folder, with the virtual environment active:

```bash
python3 campaign.py matrix-phase1.toml --server root@12.34.56.78
```

It runs the capacity search for each scenario in turn and prints the capacity table and charts at the end. Use `screen` or `tmux`, because it runs for about a day. If it stops, run the same command again: every run already on disk is reused, so it continues where it was.

To publish the results, add `--update-docs` with the files to write the table and charts into:

```bash
python3 campaign.py matrix-phase1.toml --server root@12.34.56.78 \
  --update-docs ../../../README.md ../../../docs/reference/capacity.md
```

It writes only between the `<!-- capacity:4cpu-16gb:start -->` and `<!-- capacity:4cpu-16gb-charts:start -->` markers and their end markers.

To run one scenario's search, or a fixed number of runs at one load, use `search.py` or `run.py`:

```bash
python3 search.py --server root@12.34.56.78 --scenario mail-flow --start 3000
python3 run.py --server root@12.34.56.78 --scenario mail-flow --load 6000 --runs 5
```

Add `--dry-run` to any of the three to print the Locust settings of the first run without running anything.

| Option | Default | What it sets |
|---|---|---|
| `--server` | None, required | The server as an SSH target, such as `root@12.34.56.78` |
| `--checkout` | `OpenGovMail` | The repository's folder on the server, from the SSH user's home |
| `--namespace` | `opengovmail` | The chart's namespace |
| `--host` | `mail.example.com` | The mail server's hostname, as on its certificate |
| `--ca-file` | `test_data/ca.pem` | The CA certificate the server's certificates are checked against |
| `--users-file` | `test_data/users.csv` | The test users |
| `--sink-log` | `/var/lib/opengovmail-loadtest/sink/arrivals.csv` | The outbound sink's log |
| `--out` | `results/campaign` | Where the results go |
| `--no-reset` | Off | Don't reset the server before each run |
| `--only` | Every scenario | `campaign.py` only: run these scenarios |

## How the capacity is found

The search for each scenario has three stages:

1. **Steps:** one run at the matrix's `start` load, then 1.5 times higher at each step, until a step fails.
2. **Bisection:** two runs between the last load that passed and the first that failed, each at their geometric mean. This narrows the capacity down to about 10%.
3. **Confirmation:** 5 to 10 runs at the highest load that passed, until every interval is within 10% of its mean. If the load fails, the search steps down 10% and confirms again. The failed confirmation stays in the results. Confirmation stops early when a run fails in a way more runs can't change, such as a lost message or a p95 over its target.

Each run takes these parts, in seconds:

| Run | Ramp-up | Left out from the start | Steady window | Drain | Total |
|---|---|---|---|---|---|
| Step | 60 | 120 | 300 | 90 | 510 |
| Bisection | 60 | 120 | 600 | 90 | 810 |
| Confirmation | 120 | 300 | 900 | 90 | 1290 |

The part left out from the start covers ramp-up and warm-up. During the drain, the load continues, so a message sent at the end of the window can still be delivered and isn't counted as lost.

Before each run, the server is reset to the snapshot: every workload stops, the volumes are copied back, the page cache is emptied, and the workloads start again with an empty Postfix queue. The run starts once a test user can sign in and Postfix answers.

## The scenarios

| Scenario | Load unit | What runs |
|---|---|---|
| `mail-flow` | Messages per hour | 50% inbound on port 25, 35% submitted to test users, 15% submitted to `remote.test`, with 50 delivery watchers |
| `imap-sessions` | Concurrent mail apps | `IMAPReader` users, with 600 submitted messages per hour |
| `outbound` | Messages per hour | Messages submitted to `remote.test`, with 50 mail apps |
| `signin` | Sign-ins per minute | `IMAPSignIn` users only, to show ThunderID's limit |

`scenarios.py` turns a load into an exact number of each Locust user, set with `LOAD_TEST_USER_COUNTS`, and each sender's interval, at about 30 seconds per user.

## How a run is judged

A run is **invalid**, and runs again, if something other than OpenGovMail limited it. After 3 invalid attempts at the same run, the campaign stops, because the machines need attention.

| Invalid when | Why |
|---|---|
| The load generator's CPU averages over 70% | The load generator was the bottleneck |
| The round trip is over 5 ms | The network adds to every time |
| The clocks may be more than 10 ms apart, from `chronyc tracking` on both machines | Samples from the two machines don't line up |
| An image was pulled during the run | The pull used the network and the disk |
| A sampler recorded nothing | The run can't be checked |

CPU steal doesn't make a run invalid. On a VPS whose host caps its CPU, steal rises with the load, and that cap is part of what the server can handle. A run with over 5% steal gets a note in its `run.json`, and each level's `level.json` lists its runs' steal, so the report can say how much of the CPU the host held back.

A valid run can still **fail the load**. Besides the checks in [Analyze the runs](../README.md#analyze-the-runs), the campaign adds three that the raw logs can't show:

| Check | Fails when |
|---|---|
| Offered load delivered | An operation fell short of the rate the scenario offers by more than 2%, or by more than three standard deviations of its chance variation in a short window. A mail app's rate allows for the think time it waits after each session with no action, so it's about 94% of one action a minute |
| Postfix queue growth | The queue's trend rises by more than 10 messages across the window |
| Pod restarts | A container restarted, or a pod started or stopped, during the run |

A lost message fails the load, unless the campaign traces it to a known defect in Raven. Raven v0.9.1 sometimes refuses a delivery for good with `550 5.3.0` when two deliveries to one mailbox race, or when its database is locked, so Postfix bounces mail a retry would deliver ([OpenGovMail/raven#356](https://github.com/OpenGovMail/raven/issues/356), [#357](https://github.com/OpenGovMail/raven/issues/357)). That happens at random, whatever the load, so it would fail every level. After each run, the campaign reads Postfix's mail log for those bounces, keeps them in `server/raven-bounces.json` and the run's `raven_bounces`, and counts up to that many of the run's lost messages as explained. Each level's `level.json` gives `lost` and `lost_explained`, and the report gives both. Any lost message they don't explain still fails the load.

## Results

Each run has its own folder, `results/campaign/<scenario>/<stage>-<load>/run-NN`, with:

| File | What it holds |
|---|---|
| `run.json` | `analyze.py run`'s summary, with `checks`, `validity`, and `resources`: CPU, memory, disk and network on both machines, each pod's CPU and throttling, and the Postfix queue |
| `metadata.json` | Versions of the chart, images, k3s, Locust and Python, both machines' hardware, the scenario's users and settings, and the network measurements |
| `raw/` | The raw request logs |
| `server/` | The server's samples: `node.csv`, `pods.csv`, `restarts.csv` and `postfix-queue.csv` |
| `loadgen-node.csv` | The load generator's samples |
| `locust.log`, `locust_*.csv` | Locust's output |

An invalid run is kept as `run-NN.invalid-K`. Each load's folder has `level.json`, each scenario's folder has `search.json`, and `campaign.json` sums up the campaign.

## Reproduce the numbers

To check published numbers, set up both machines at the version the report names, with the same hardware profile, and run one scenario:

```bash
python3 search.py --server root@12.34.56.78 --scenario mail-flow --start <half the published capacity>
```

Your capacity should be within about 10% of the published one, and your p95 at that load inside its published interval. A different provider or CPU model can give different numbers. `metadata.json` records both, so you can compare.

## Run the unit tests

The campaign's unit tests run with the load test's, from `test/load`:

```bash
python3 -m unittest -v
```

## Files

| File | Runs on | What it does |
|---|---|---|
| `setup_server.sh` | Server | First-boot setup |
| `setup_loadgen.sh` | Load generator | First-boot setup |
| `values.yaml`, `issuer.yaml` | Server | The chart values and the private CA |
| `server.py` | Server | Snapshot, reset, samplers, versions and image pulls, called by `run.py` over SSH |
| `samplers.py` | Both | Records CPU, memory, disk and network, and each pod's CPU, throttling, memory and restarts |
| `run.py` | Load generator | One run, from reset to `run.json` |
| `search.py` | Load generator | One scenario's capacity search |
| `campaign.py` | Load generator | Every scenario in a matrix, then the report |
| `scenarios.py`, `checks.py` | Load generator | The scenarios' settings, and the run checks |
| `matrix-phase1.toml` | Load generator | The phase 1 matrix |
