# Run the load test

This load test sends mail and reads mailboxes on an OpenGovMail server with [Locust](https://locust.io/), so you can see how the server behaves under load. It signs in as users that already exist on the server and checks every reply. A request counts as successful only when the server gives the reply a working mail app expects.

The test uses two kinds of Locust user:

| User | Tag | What it does |
|---|---|---|
| `SMTPLoadTester` | `smtp` | Connects to port 587, upgrades with STARTTLS, signs in and sends plain text, HTML, attachment and bulk messages to other test users |
| `IMAPLoadTester` | `imap` | Connects to port 993 over TLS, signs in, then checks the inbox, lists folders or fetches the newest messages |

Each task opens its own connection. Locust reports the connection and sign-in as `login`, and the rest of the task under the task's name.

## Before you begin

You need:

- Python 3.12 or later on the machine that sends the load.
- Network access from that machine to ports 587 and 993 on the server.
- Test users on the server. Create them as [Add users](../../docs/how-to/add-users.md) describes. The test doesn't create users, and it stops at start if it has none.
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

2. List the test users in `test_data/users.csv`, with a header row:

   ```csv
   username,email,password
   <username>,<username>@example.com,<password>
   ```

   The test signs in with `username` and `password`, and sends mail to the `email` addresses. Git ignores `test_data/` and `results/`, so the passwords aren't committed.

## Settings

The mail server comes from Locust's `--host` option. Everything else comes from environment variables. There is no settings file.

| Setting | Default | What it sets |
|---|---|---|
| `--host` or `LOCUST_HOST` | None, required | The mail server's hostname, such as `mail.example.com`. A URL such as `https://mail.example.com` also works, for the Locust web UI. Ports in it are ignored |
| `LOAD_TEST_CA_FILE` | The system's trusted CAs | A PEM file with the CA that signed the server's certificate |
| `LOAD_TEST_USERS_FILE` | `test_data/users.csv` in this folder | The users file |
| `LOAD_TEST_TIMEOUT` | `30` | Seconds to wait for a reply before a request fails as `timeout` |

The test always verifies the server's certificate and hostname, and you can't turn that off. Connect with the hostname on the certificate. If the load generator can't resolve it, add it to `/etc/hosts`.

The test stops at start, with exit status 1, if the host, the users file or the CA file is missing or wrong.

## Run the test

Run the test without the web UI, for 5 minutes with 20 users, and save the results:

```bash
mkdir -p results
LOAD_TEST_CA_FILE=<path to ca.pem> locust -f locustfile.py \
  --headless --host mail.example.com \
  --users 20 --spawn-rate 2 --run-time 5m \
  --csv results/run --html results/run.html
```

To run only one kind of user, add `--tags smtp` or `--tags imap`.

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

A rate-limit or greylisting reply is a failure, because a mail app would have to retry. The rate the server can sustain is the rate it reaches without them.

## Run the unit tests

The unit tests check how replies are classified and how settings are read. They need only Python:

```bash
python3 -m unittest -v
```

## Update the dependencies

`requirements.in` lists the direct dependencies. `requirements.txt` pins every package to one version and hash, for Python 3.12 on Linux. To update them, edit `requirements.in` if needed, then regenerate `requirements.txt` with Docker:

```bash
docker run --rm --platform linux/amd64 -v "$PWD":/w -w /w python:3.12-slim sh -c \
  'pip install -q pip-tools && pip-compile --quiet --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url --upgrade --output-file requirements.txt requirements.in'
```
