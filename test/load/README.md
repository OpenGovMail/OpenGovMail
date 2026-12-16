# Run the load test

This load test sends mail and reads mailboxes on an OpenGovMail server with [Locust](https://locust.io/), so you can see how the server behaves under load. To measure the server's capacity with confidence intervals, run a whole campaign with the scripts in [campaign/](campaign/README.md). It signs in as users that already exist on the server and checks every reply. A request counts as successful only when the server gives the reply a working mail app expects.

The test has six kinds of Locust user. Most behave like mail apps; `InboundSender` behaves like another mail server sending to yours:

| User | Tag | What it does | Requests it reports |
|---|---|---|---|
| `SMTPSender` | `smtp` | Sends one message every `LOAD_TEST_SEND_INTERVAL` seconds, each on its own connection to port 587, to one random test user | `connect`, `starttls`, `auth`, `data`, and `send` for the whole session |
| `IMAPReader` | `imap` | Stays signed in on port 993. It waits in IDLE between actions, fetches new mail when IDLE reports it, and signs out and back in from time to time | `connect`, `login`, `list`, `select`, `idle`, `fetch_new`, the actions below, `logout` |
| `IMAPSignIn` | `signin` | Signs in and out every `LOAD_TEST_SIGNIN_INTERVAL` seconds. Each sign-in checks the password with ThunderID, so this measures ThunderID on its own | `connect`, `login`, `logout` |
| `InboundSender` | `inbound` | Sends one message every `LOAD_TEST_INBOUND_INTERVAL` seconds to port 25, as another mail server would: from `inbound@loadgen.test`, without signing in, with STARTTLS when the server offers it. Each message goes to a mailbox a `DeliveryWatcher` is watching | `connect`, `starttls`, `data`, and `session` for the whole session, all of type `INBOUND` |
| `DeliveryWatcher` | `inbound` | Stays signed in to one mailbox on port 993 and records when each message from an `InboundSender` arrives in it | `connect`, `login`, `select`, `watch`, and `delivery` of type `INBOUND` for each message |
| `OutboundSender` | `outbound` | Sends one message every `LOAD_TEST_OUTBOUND_INTERVAL` seconds on port 587, signed in as a test user, to an address at `remote.test`. Postfix queues it, OpenDKIM signs it, and Postfix delivers it to the outbound sink on the load generator | `connect`, `starttls`, `auth`, `data`, `send`, and `delivery` for each message, all of type `OUTBOUND` |

After each think time, an `IMAPReader` does one of these actions. The shares are in `READ_ACTIONS` in `imap_tester.py`:

| Action | Share | What it does |
|---|---|---|
| `fetch_headers` | 40% | Fetches the headers, flags and sizes of the newest 20 messages |
| `fetch_body` | 20% | Fetches one whole message from the newest 50, without marking it read |
| `status` | 15% | Gets the message counts of every folder |
| `list` | 10% | Lists the folders |
| `search` | 5% | Searches subjects for a word |
| `flag` | 7% | Sets or clears `\Seen` or `\Flagged` on one message |
| `move` | 3% | Moves one message to the `Archive` folder, which it creates if needed. Raven has no `MOVE` command, so it copies the message, marks it deleted and expunges it, as mail apps do |

Messages are 70% about 4 KB, 25% about 40 KB and 5% with a 1 MB attachment. Each one is built before its clock starts, so only the server's time is measured.

Every user keeps to a fixed schedule. If a request runs long, the next one starts late instead of being skipped, and the lateness is logged with it. A server that slows down therefore can't lower the load or hide slow requests.

A failed step is reported on that step and on `send` or `session`, so Locust's `Aggregated` row counts it twice. The raw log below has one row per request, for exact numbers.

## Before you begin

You need:

- Python 3.12 or later on the machine that sends the load.
- Network access from that machine to ports 25, 587 and 993 on the server, and to ThunderID on port 8090. For `OutboundSender`, the server's pods also need to reach port 25 on that machine.
- The `RAVEN_SYSTEM` client secret, the value of `global.ravenIdp.clientSecret`, to create the test users. The test itself doesn't create users, and it stops at start if it has none.
- If the server's certificate is signed by a private or self-signed CA, a PEM file with that CA certificate.

The chart's default Postfix settings allow 10 connections a minute from one client address. Above that, Postfix refuses connections from the load generator, and the test reports them as `rate_limited` failures. To measure the server rather than that limit, exempt the load generator's address in your values file and upgrade the installation:

```yaml
postfix:
  clientLimits:
    exceptions:
      - 12.34.56.78/32
```

The exemption doesn't let the load generator relay mail. Remove it after the test.

## Set up

1. From the repository root, create a virtual environment in this folder and install the pinned dependencies:

   ```bash
   cd test/load
   python3 -m venv .venv
   . .venv/bin/activate
   pip install --require-hashes -r requirements.txt
   ```

   `--require-hashes` makes pip refuse any package that doesn't match the hash in `requirements.txt`.

2. Create the test users in ThunderID's `default` organization unit. This creates `loadtest0001` to `loadtest1000`, each with a random password, and lists them in `test_data/users.csv`:

   ```bash
   export LOAD_TEST_CA_FILE=<path to ca.pem>
   LOAD_TEST_THUNDER_CLIENT_SECRET=<RAVEN_SYSTEM client secret> \
     python3 provision_users.py --count 1000 --domain example.com
   ```

   ThunderID's address defaults to `https://<domain>:8090`; set `--thunder-url` for an external ThunderID. Users already in `users.csv` are skipped, so you can run it again to add more. A user that exists in ThunderID but isn't in the file is reported, because its password is unknown.

   The test signs in with the `email` address and `password`, as a mail app does, and sends mail to the same addresses. Git ignores `test_data/` and `results/`, so the passwords aren't committed. To use users you created another way, list them in the same format:

   ```csv
   username,email,password
   <username>,<username>@example.com,<password>
   ```

3. Fill each user's inbox with the same 200 messages. They arrive on port 25 from `seed@loadgen.test`, as mail from another server would:

   ```bash
   python3 seed_mailboxes.py --host mail.example.com --messages 200 --seed 1
   ```

   The same `--seed` gives the same messages every time: 70% about 4 KB, 25% about 40 KB and 5% with a 256 KB attachment, about 30 KB each on average. 1000 users with 200 messages each come to about 6 GB: roughly half in Raven's databases and half as attachments in SeaweedFS. Check that `raven.persistence.size` and SeaweedFS's volume have room. The script waits until IMAP shows every message, skips inboxes that already hold them, reports any inbox that holds some but fewer, and saves a summary in `results/`.

   One address sending this much mail on port 25 needs to be exempt from Postfix's client limits, or the run stops with `rate_limited` failures.

4. For `OutboundSender`, set up the outbound sink as [Outbound delivery and DKIM](#outbound-delivery-and-dkim) describes. Skip this step if you leave `OutboundSender` out.

5. Record how much data the test uses. From the repository root, on a machine where `kubectl` reaches the cluster, run:

   ```bash
   test/load/storage_usage.sh <namespace>
   ```

   It prints the size of Raven's databases and of SeaweedFS's data, which holds the attachments, in KiB.

## Settings

The mail server comes from Locust's `--host` option. Everything else comes from environment variables. There is no settings file.

| Setting | Default | What it sets |
|---|---|---|
| `--host` or `LOCUST_HOST` | None, required | The mail server's hostname, such as `mail.example.com`. A URL such as `https://mail.example.com` also works, for the Locust web UI. Ports in it are ignored |
| `LOAD_TEST_CA_FILE` | The system's trusted CAs | A PEM file with the CA that signed the server's certificate |
| `LOAD_TEST_USERS_FILE` | `test_data/users.csv` in this folder | The users file |
| `LOAD_TEST_TIMEOUT` | `30` | Seconds to wait for a reply before a request fails as `timeout` |
| `LOAD_TEST_SEND_INTERVAL` | `60` | Seconds between messages from one `SMTPSender`. 100 senders at 60 send 6,000 messages an hour |
| `LOAD_TEST_THINK_MIN`, `LOAD_TEST_THINK_MAX` | `30`, `90` | Range of seconds an `IMAPReader` waits in IDLE between actions |
| `LOAD_TEST_SESSION_MINUTES` | `15` | Average minutes an `IMAPReader` stays signed in before it signs out and back in |
| `LOAD_TEST_SIGNIN_INTERVAL` | `10` | Seconds between sign-ins from one `IMAPSignIn` |
| `LOAD_TEST_INBOUND_INTERVAL` | `60` | Seconds between messages from one `InboundSender` |
| `LOAD_TEST_OUTBOUND_INTERVAL` | `60` | Seconds between messages from one `OutboundSender` |
| `LOAD_TEST_LOSS_SECONDS` | `60` | Seconds after the server accepts a message by which it must be delivered, in the inbox or at the outbound sink, or it counts as lost |
| `LOAD_TEST_SINK_LOG` | `results/sink/arrivals.csv` in this folder | The file `outbound_sink.py` writes arrivals to and `OutboundSender` reads them from |
| `LOAD_TEST_RAW_DIR` | `results/raw` in this folder | Where the raw request log goes |
| `LOAD_TEST_USER_COUNTS` | None | An exact number of each user class to start instead of sharing `--users` by weight, such as `SMTPSender=18,DeliveryWatcher=50`. Classes it leaves out don't run, and `--users` must be the sum. The campaign scripts set it |

The test always verifies the server's certificate and hostname, and you can't turn that off. Connect with the hostname on the certificate. If the load generator can't resolve it, add it to `/etc/hosts`.

The test stops at start, with exit status 1, if the host, the users file, the CA file or another setting is missing or wrong.

## Run the test

Run the test without the web UI, for 5 minutes with 30 users, and save the results:

```bash
LOAD_TEST_CA_FILE=<path to ca.pem> locust -f locustfile.py \
  --headless --host mail.example.com \
  --users 30 --spawn-rate 2 --run-time 5m \
  --csv results/run --html results/run.html
```

Locust shares the users among `SMTPSender`, `IMAPReader`, `IMAPSignIn`, `InboundSender`, `DeliveryWatcher` and `OutboundSender` by their weights, 3, 2, 1, 2, 1 and 1. To run some of them only, name them after the options, for example `IMAPReader`, or add `--tags smtp`, `--tags imap`, `--tags signin`, `--tags inbound` or `--tags outbound`.

A test with `OutboundSender` stops at start unless the outbound sink is running. To run the others without it, add `--exclude-tags outbound`.

To use the web UI instead, leave out `--headless`, `--users`, `--spawn-rate` and `--run-time`, and open `http://localhost:8089`.

## Read the results

Locust exits with status 1 if any request failed. Each failure starts with its error class:

| Error class | Meaning |
|---|---|
| `rate_limited` | A 4xx reply saying the client sent too much, such as `421 4.7.0 Error: too many connections` from Postfix or `451 4.7.1 Ratelimit exceeded` from Rspamd |
| `greylisted` | A 4xx reply from greylisting, such as `451 4.7.1 Try again later` |
| `temporary` | Any other 4xx reply, including 421, 450, 451 and 452 |
| `permanent` | Any 5xx reply, such as `535 5.7.8` for a wrong password |
| `timeout` | No reply within `LOAD_TEST_TIMEOUT` |
| `connection` | The connection was refused, reset or closed |
| `tls` | The TLS handshake or the certificate check failed |
| `rejected` | IMAP only: the server answered `NO`, such as for a wrong password |
| `protocol` | Any other unexpected reply |
| `lost` | `delivery` only: the server accepted a message, but it wasn't in the inbox or at the outbound sink within `LOAD_TEST_LOSS_SECONDS` |
| `duplicate` | `delivery` only: the same message was stored in the inbox, or reached the outbound sink, twice |
| `dkim` | `OUTBOUND` `delivery` only: the message reached the sink without a DKIM signature, or with one that doesn't verify |

A rate-limit or greylisting reply is a failure, because a mail app would have to retry. The rate the server can sustain is the rate it reaches without them.

### Inbound delivery and lost mail

`delivery` is the time from the start of an `InboundSender` session on port 25 until the `DeliveryWatcher` sees the message in the inbox. It covers the whole path: Postfix, Rspamd, OpenDKIM checks and storage in Raven. Each message carries a unique token in an `X-Load-Test-Token` header, so the watcher matches it to its send. Only messages the server accepted with `250` are timed.

One lost message makes the run fail, because mail the server accepted must never disappear. A message still on its way when the test stops counts neither as delivered nor as lost; the log gives how many there were. Keep the senders running at least `LOAD_TEST_LOSS_SECONDS` longer than the part of the run you judge, or ignore the last minute of sends.

How the watcher sees new mail affects the times:

- **IDLE:** the watcher waits in IDLE and fetches the token of each new message as soon as the server reports it. Raven checks for new mail every 0.5 seconds during IDLE, so delivery times include up to about 0.55 seconds, 0.28 seconds on average, of waiting for that check.
- **Renewal:** the watcher ends IDLE and checks for new mail every 10 seconds. Raven takes the message count when IDLE starts, so a message stored just before that raises no new-mail report; the renewal finds it, up to 10 seconds late.
- **NOOP:** if the server doesn't offer IDLE, the watcher polls with NOOP every second instead, and logs a warning. Times then include up to a second of polling.

Each watcher in IDLE adds a few database queries a second to Raven, so watch tens of mailboxes, not thousands. Watcher number n in each Locust process takes the nth user in `users.csv`, and senders only send tracked mail to mailboxes watched in their own process.

All the mail comes from the load generator's address on port 25, so that address needs to be exempt from Postfix's client limits, as for seeding.

### Outbound delivery and DKIM

`OUTBOUND` `delivery` is the time from the start of an `OutboundSender` session on port 587 until another domain's mail server has the whole message. It covers sign-in, the Postfix queue, OpenDKIM signing and delivery over SMTP. Nothing goes to the internet: `remote.test` is a reserved name, and the cluster's CoreDNS points it at `outbound_sink.py` on the load generator. The sink keeps no mail. For each message it records the time, the token and whether the DKIM signature verifies, and `OutboundSender` reads that as the test runs.

A message that arrives unsigned, or with a signature that doesn't verify, counts as a `dkim` failure, with its time. One that doesn't arrive within `LOAD_TEST_LOSS_SECONDS` counts as lost.

To set it up:

1. Save OpenDKIM's public key record, so the sink can check signatures without public DNS. Replace `example.com` with your domain:

   ```bash
   kubectl -n opengovmail exec <release>-opendkim-0 -- cat /etc/dkimkeys/example.com/mail.txt > test_data/dkim.txt
   ```

2. Point `remote.test` at the load generator. On k3s, run this from the repository root where `kubectl` reaches the cluster, with the address the server's pods reach the load generator on:

   ```bash
   test/load/remote_test_dns.sh 12.34.56.78
   ```

   It adds the records to the `coredns-custom` ConfigMap, which k3s doesn't overwrite. On other clusters, add the server block from the script to CoreDNS's Corefile. Remove the records after the test with `test/load/remote_test_dns.sh --remove`.

3. On the load generator, start the sink in this folder and leave it running. Port 25 needs root:

   ```bash
   sudo .venv/bin/python outbound_sink.py --dkim-key test_data/dkim.txt \
     --tls-cert <certificate.pem> --tls-key <key.pem>
   ```

   With a certificate, the sink offers STARTTLS, as most mail servers do, so the time includes Postfix's TLS handshake. Postfix doesn't check the certificate of other servers, so a self-signed one works. Without `--tls-cert`, mail arrives in plain text. Run Locust on the same machine as the sink, because it reads the sink's file.

While a test runs, record the Postfix queue with:

```bash
test/load/postfix_queue.sh opengovmail 5 > results/postfix-queue.csv
```

It prints the number of messages in the incoming, active, deferred and hold queues every 5 seconds. A queue that keeps growing means Postfix can't deliver as fast as mail arrives, so that load can't be sustained even if every message is delivered in time.

### The raw request log

Each Locust process writes every request to its own CSV file in `results/raw/`, named `requests-<time>-<host>-<process>.csv`. Locust's own CSV includes the warm-up and rounds the times, so the analysis uses these files instead. The columns are:

| Column | Meaning |
|---|---|
| `started` | When the request started, in Unix seconds |
| `user` | The Locust user class that made it |
| `type`, `name` | `SMTP`, `IMAP`, `INBOUND` or `OUTBOUND`, and the request name from the tables above |
| `response_ms` | How long the server took, in milliseconds |
| `late_ms` | How late the request started against its schedule, in milliseconds. Add it to `response_ms` for the time a user would have waited |
| `bytes` | Bytes sent or fetched |
| `ok` | `1` for success, `0` for failure |
| `error_class`, `error` | For a failure, the error class and the message |
| `detail` | For `INBOUND` and `OUTBOUND` requests, the message's token, to follow one message from its send to its delivery |

## Analyze the runs

`analyze.py` turns the raw logs into capacity numbers with 95% confidence intervals. It needs only Python. Requests inside one run depend on each other, so each run counts as one sample, and the intervals come from the spread between runs at the same load.

1. Get the statistics for each run, over its steady window. By default the window starts 300 seconds after the first request, after ramp-up and warm-up, and lasts 900 seconds:

   ```bash
   python3 analyze.py run results/raw -o results/run1.json
   ```

   Give the raw files or folders of every Locust process in the run. Change the window with `--skip` and `--duration`, or start it at a Unix time with `--start`. A delivery or a lost message belongs to the window its send started in. The output gives each request's count, throughput and p50, p95 and p99, the error rate, lost messages, lateness, drift and an MSER-5 check of the warm-up length.

2. Combine the runs at one load:

   ```bash
   python3 analyze.py level results/run*.json --scenario mail-flow --load 6000 -o results/level-6000.json
   ```

   It gives the verdict, `pass` or `fail` with the reasons, and the stopping rule: `add a run` until there are 5 runs and every interval is within 10% of its mean, then `enough`, or `high variance` after 10 runs.

3. Build the capacity table and charts from the levels of every scenario:

   ```bash
   python3 analyze.py report results/level-*.json --profile 4cpu-16gb
   ```

   With `--update-docs README.md ../../docs/reference/capacity.md`, it writes the table between `<!-- capacity:4cpu-16gb:start -->` and `<!-- capacity:4cpu-16gb:end -->`, and the Mermaid charts of p95 against load between `<!-- capacity:4cpu-16gb-charts:start -->` and `<!-- capacity:4cpu-16gb-charts:end -->`. It changes nothing else in the files. A scenario's capacity is its highest load that passed with enough runs.

A load passes only if all of these hold:

| Check | Requirement |
|---|---|
| Inbound delivery, port 25 until the message is in the inbox | p95 under 5 s |
| Sending, the whole session on port 587 | p95 under 2 s |
| Outbound delivery, port 587 until the outbound sink has it | p95 under 10 s |
| IMAP sign-in | p95 under 1 s |
| IMAP FETCH of headers, bodies and new mail | p95 under 1 s |
| Each p95 above | Under its target in every run, and the upper end of its 95% interval under it too |
| Errors, rate limits included | The upper end of the 95% interval under 1% |
| Lost messages | None |
| Lateness | Under 0.5% of operations start more than 1 s late, in every run |
| Steadiness | Throughput drifts under 5% across the window, or by no more than three standard deviations of what chance gives at the run's volume (a run of a few hundred operations a minute varies more than 5% by chance), and no p95 rises 20% or more from the first half to the second while the second half's p95 is over half its target, in every run. A rise far below the target is chance, such as a few slow requests on a busy host |

The p95 targets apply to the time a user waited: the response time plus how late the request started. A slow server therefore can't pass by sending fewer requests.

How the intervals are computed:

- **p95 and throughput:** the mean of the runs' values ± t(0.975, R − 1) · s / √R, where R is the number of runs and s their standard deviation.
- **Errors:** each operation counts once: a whole send session, not each of its steps. If a chi-square test finds the runs share one error rate, the runs' counts are pooled into a Wilson interval. Otherwise, the runs' error rates get a t interval.
- **p95 trend:** only judged with at least 100 successful requests in each half of the window.

`analyze.py` can't check from the raw logs that the server handled the whole offered load, that the Postfix queue stayed flat, or that no pod restarted. The campaign scripts in [campaign/](campaign/README.md) make those checks and add them to each run's summary under `checks`, and `level` judges them when every run has them. Otherwise `level` lists them under `not_checked`: check the queue with `postfix_queue.sh`, and the pods with `kubectl get pods`, for each run.

## Run the unit tests

The unit tests check how replies are classified, how settings are read, the message mix, the schedule, the raw log, IMAP parsing, how deliveries are matched to their sends, and the outbound sink's DKIM checks, the statistics in `analyze.py` against values computed by hand, and the campaign scripts' samplers, checks and search. They need only Python 3.12 or later. The sink's tests and the campaign tests that load Locust run when the dependencies from `requirements.txt` are installed, and the sink's need `openssl` too:

```bash
python3 -m unittest -v
```

## Update the dependencies

`requirements.in` lists the direct dependencies. `requirements.txt` pins every package to one version and hash, for Python 3.12 on Linux. To update them, edit `requirements.in` if needed, then regenerate `requirements.txt` with Docker:

```bash
docker run --rm --platform linux/amd64 -v "$PWD":/w -w /w python:3.12-slim sh -c \
  'pip install -q pip-tools && pip-compile --quiet --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url --upgrade --output-file requirements.txt requirements.in'
```
