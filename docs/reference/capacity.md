# Capacity

This page gives how much load one OpenGovMail installation handled on a server with 4 vCPUs and 16 GB of memory, and how it was measured. Use it to size a server and to check whether a change makes OpenGovMail slower.

The numbers are for chart 0.7.0, measured from 15 to 17 December 2026, in phase 1 of the capacity campaign ([#526](https://github.com/OpenGovMail/OpenGovMail/issues/526)). Phase 1 covers the core mail functions only, with Rspamd off. [Limits of the numbers](#limits-of-the-numbers) lists what they don't cover.

## Summary

The sustained load is the highest load that met every service level objective in each of 10 runs. The p95 times are the mean of the 10 runs' p95, with the half-width of its 95% confidence interval.

<!-- capacity:4cpu-16gb:start -->
| Workload | Sustained load | p95 at that load (95% CI) |
|---|---|---|
| Mail flow | 16,600 messages per hour | Sending 0.54 ± 0.11 s, Inbound delivery 1.26 ± 0.29 s (high variance) |
| Mail apps over IMAP | 203 concurrent users | Sign-in 0.21 ± 0.04 s, FETCH 0.56 ± 0.02 s (high variance) |
| Outbound relay | 11,200 messages per hour | Outbound delivery 0.48 ± 0.09 s (high variance) |
| Errors and loss | | 0.00% (CI 0.00% to 0.01%), 0 lost |
<!-- capacity:4cpu-16gb:end -->

"High variance" means the 10 runs didn't bring every interval within 10% of its mean. The interval is still valid, just wider.

The workloads are measured one at a time, so the numbers don't add up: a server that handles 16,600 messages an hour doesn't also serve 203 mail apps at once.

## Service level objectives

A load passes only if every run at it meets all of these.

| Objective | Target |
|---|---|
| Inbound delivery, from port 25 until the message is in the mailbox | p95 under 5 s |
| Sending, from submission on port 587 until the server accepts the message | p95 under 2 s |
| Outbound delivery, from submission until the remote server accepts the message | p95 under 10 s |
| IMAP sign-in and FETCH | p95 under 1 s |
| Lost messages | None |
| Errors, with rate-limit refusals counted as errors | Under 1%, for the upper bound of the 95% interval |

## What the campaign found

- **ThunderID is the first limit, not the server's hardware.** At each sustained load, the server's CPU was 24% to 34% busy and used 3.3 to 3.6 GB of its 16 GB of memory. Above 11,200 outbound messages an hour, every failed load failed because the mail apps' sign-in p95 went over 1 s, while outbound delivery stayed under 4 s. At those loads, ThunderID used 0.54 CPU on average, and its 1 CPU limit throttled it 36% of the time.
- **The chart's default resource limits are too low for these loads.** The campaign raised ThunderID's CPU limit from 0.2 to 1 CPU, and Raven's from 0.5 CPU and 512 MiB to 3 CPUs and 8 GiB, because Raven ran out of memory while the mailboxes were seeded. At the sustained loads, ThunderID used 0.26 to 0.31 CPU, more than its default limit. With the default limits, expect lower numbers.
- **Sign-in time rises the longer the load lasts.** The sign-in scenario, which only signs in, found no rate it could sustain. At 223 sign-ins a minute, p95 stayed at 0.30 s but more than doubled across the 15-minute window, so the campaign stopped. A mail app keeps its connection open, so 203 mail apps signed in only about 12 times a minute, well below that rate.
- **No mail was lost at any sustained load.** Above them, 8 messages were lost in 4 loads. Postfix bounces traced 5 of them to Raven v0.9.1, which sometimes refuses a delivery for good when two deliveries to one mailbox race or its database is locked ([OpenGovMail/raven#356](https://github.com/OpenGovMail/raven/issues/356), [#357](https://github.com/OpenGovMail/raven/issues/357)). The other 3 weren't traced.
- **No request failed at any sustained load.** The runs there made 263,004 requests with no errors and no rate-limit refusals.
- **Above capacity, times drift instead of failing at once.** The loads just above each capacity failed because p95 kept rising through the run, by up to 337% for IMAP FETCH at 225 mail apps, not because an objective failed from the start.

## Test environment

| | Server under test | Load generator |
|---|---|---|
| CPU | 4 shared vCPUs, AMD EPYC 9355P | 1 vCPU, AMD EPYC 9354P |
| Memory | 16 GB | 4 GB |
| Operating system | Debian 13, single-node k3s v1.36.5+k3s1 | Debian 13, Locust 2.48.0 on Python 3.13.5 |

Both machines were VPSs in the same data centre, with a round trip of 1.6 ms and clocks within 0.1 ms.

The server ran chart 0.7.0 with these images:

| Component | Image |
|---|---|
| Postfix | `ghcr.io/opengovmail/opengovmail-smtp:0.7.0` |
| OpenDKIM | `ghcr.io/opengovmail/opengovmail-dkim:0.7.0` |
| Raven | `ghcr.io/opengovmail/raven:v0.9.1` |
| ThunderID | `ghcr.io/thunder-id/thunderid:1.0.2` |
| SeaweedFS | `docker.io/chrislusf/seaweedfs:4.51` |

The installation started from `values-example.yaml`, with these differences:

| Setting | Campaign | `values-example.yaml` | Why |
|---|---|---|---|
| Rspamd and Unbound | Off | Off, the chart's default | Rspamd's blocklist lookups would flood public DNS blocklists, which block heavy users, and add their latency. Phase 2 measures Rspamd |
| Nextcloud and Tuwunel | Off | On | Phase 1 measures mail only |
| Autodiscovery | Off | On | It needs public DNS |
| Backups | Off | On, the chart's default | A backup during a run would change the results. Phase 3 measures one |
| TLS certificates | A private CA | Let's Encrypt | The test domain isn't public |
| Raven resources | Limit 3 CPUs and 8 GiB | Limit 0.5 CPU and 512 MiB, the chart's default | Raven ran out of memory while the mailboxes were seeded |
| SeaweedFS resources | Limit 2 CPUs and 4 GiB | Limit 1 CPU and 1 GiB, the chart's default | To measure the hardware, not the limit |
| ThunderID resources | Limit 1 CPU and 1 GiB | Limit 0.2 CPU and 100 MiB, the ThunderID chart's default | To measure the hardware, not the limit |

The server had 1,000 test users, with 195,944 messages seeded in their inboxes, 185 to 200 each.

## Scenarios

| Scenario | Load unit | What runs |
|---|---|---|
| Mail flow | Messages per hour | 50% inbound on port 25, 35% submitted to other test users, 15% submitted to an external domain, with 50 mail apps watching for delivery |
| Mail apps over IMAP | Concurrent mail apps | Mail apps that sign in and fetch headers and messages, about one action a minute each, with 600 messages an hour submitted |
| Outbound relay | Messages per hour | Messages submitted to an external domain, which a test server on the load generator accepts, with 50 mail apps |
| Sign-in | Sign-ins per minute | IMAP sign-ins only, to show ThunderID's limit |

## Method

The campaign finds each scenario's capacity in three stages:

1. **Steps:** one run at a low load, then 1.5 times higher each step, until a step fails.
2. **Bisection:** two runs between the last load that passed and the first that failed.
3. **Confirmation:** 5 to 10 runs at the highest load that passed, until every interval is within 10% of its mean. If the load fails, the search steps down 10% and confirms again.

| Run | Ramp-up | Left out from the start | Measured window | Drain | Total |
|---|---|---|---|---|---|
| Step | 60 s | 120 s | 300 s | 90 s | 510 s |
| Bisection | 60 s | 120 s | 600 s | 90 s | 810 s |
| Confirmation | 120 s | 300 s | 900 s | 90 s | 1,290 s |

The part left out from the start covers the ramp-up and warm-up. During the drain, the load continues, so a message sent at the end of the window can still arrive and isn't counted as lost.

Each run is one sample, and starts from the same state: the server's volumes are restored from a snapshot, the page cache is emptied and the Postfix queue is empty.

A run is invalid, and runs again, when something other than OpenGovMail limited it: the load generator's CPU averaged over 70%, the round trip went over 5 ms, the clocks drifted more than 10 ms, or an image was pulled. At the sustained loads, the load generator's CPU stayed at or under 9%.

A valid run fails the load when any of these happens:

- A p95 is over its objective.
- A p95 or the throughput drifts across the window.
- An operation falls short of the rate the scenario offers.
- The Postfix queue grows by more than 10 messages.
- A container restarts.
- A message is lost that the Raven bounces above don't explain.

The p95 intervals are Student-t 95% intervals across the runs. The error-rate intervals are Wilson 95% intervals, with the runs' requests pooled.

## Results

Each chart shows the mean p95 at every load the campaign measured, passed or failed, against its objective. They include loads from searches that were restarted after fixes to the campaign scripts. The loads are evenly spaced, not to scale.

<!-- capacity:4cpu-16gb-charts:start -->
```mermaid
xychart-beta
    title "Mail flow: sending p95 against load, target 2 s"
    x-axis "Messages per hour" [3000, 4500, 6750, 9090, 10100, 11200, 12400, 15200, 16600, 16700, 18500, 18600, 20600, 22800, 34200]
    y-axis "p95 (s)" 0 --> 2.4
    line [0.321, 0.421, 0.461, 0.669, 0.452, 0.746, 0.376, 0.533, 0.541, 1.439, 0.603, 0.575, 0.495, 1.536, 0.627]
    line [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2]
```

```mermaid
xychart-beta
    title "Mail flow: inbound delivery p95 against load, target 5 s"
    x-axis "Messages per hour" [3000, 4500, 6750, 9090, 10100, 11200, 12400, 15200, 16600, 16700, 18500, 18600, 20600, 22800, 34200]
    y-axis "p95 (s)" 0 --> 6
    line [0.674, 1.022, 1.263, 1.233, 1.150, 0.876, 1.007, 1.063, 1.256, 2.114, 1.153, 1.023, 0.904, 1.749, 0.726]
    line [5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5]
```

```mermaid
xychart-beta
    title "Mail apps over IMAP: sign-in p95 against load, target 1 s"
    x-axis "Concurrent users" [100, 122, 150, 184, 203, 225]
    y-axis "p95 (s)" 0 --> 1.2
    line [0.132, 0.246, 0.203, 0.411, 0.214, 0.651]
    line [1, 1, 1, 1, 1, 1]
```

```mermaid
xychart-beta
    title "Mail apps over IMAP: fetch p95 against load, target 1 s"
    x-axis "Concurrent users" [100, 122, 150, 184, 203, 225]
    y-axis "p95 (s)" 0 --> 1.2
    line [0.553, 0.629, 0.585, 0.793, 0.556, 0.842]
    line [1, 1, 1, 1, 1, 1]
```

```mermaid
xychart-beta
    title "Outbound relay: outbound delivery p95 against load, target 10 s"
    x-axis "Messages per hour" [1500, 2250, 3380, 5070, 7600, 11200, 11400, 12500, 13900, 15400, 17100, 18900, 20900, 25600]
    y-axis "p95 (s)" 0 --> 12
    line [0.413, 0.479, 0.474, 0.570, 0.486, 0.483, 0.428, 0.540, 1.400, 1.004, 1.820, 2.964, 0.707, 1.865]
    line [10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10]
```

```mermaid
xychart-beta
    title "Sign-in rate: sign-in p95 against load, target 1 s"
    x-axis "Sign-ins per minute" [30, 45, 67.5, 101, 152, 223, 228, 248, 276, 307, 341, 342, 379, 419, 513]
    y-axis "p95 (s)" 0 --> 2.3
    line [0.252, 0.148, 0.139, 0.218, 0.350, 0.297, 0.204, 0.504, 0.793, 1.093, 0.864, 0.555, 0.374, 1.872, 1.872]
    line [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]
```
<!-- capacity:4cpu-16gb-charts:end -->

In each chart, the first line is the measured p95 and the second, flat line is the objective.

### How each search ended

| Scenario | Passed | Failed, and why |
|---|---|---|
| Mail flow | Steps to 15,200, bisections at 18,600 and 20,600, and 10 runs at 16,600 | 22,800: sending p95 rose 30% across the window. 20,600 confirmation: 1 message lost and not traced. 18,500 confirmation: in 1 of 10 runs, the sending and inbound delivery p95 rose about 300% across the window |
| Mail apps over IMAP | Steps to 150, bisections at 184 and 203, and 10 runs at 203 | 225: FETCH p95 rose 337% across the window |
| Outbound relay | Steps to 17,100 and 10 runs at 11,200 | 25,600, 18,900, and confirmations at 17,100, 15,400, 13,900 and 12,500: the mail apps' sign-in p95 went over 1 s in a run. 20,900: 1 message lost and not traced |
| Sign-in | Steps to 342, and the bisection at 379 | 513 and 419: p95 over 1 s. Confirmations from 379 down to 223: p95 went over 1 s or rose across the window. The campaign stopped after 6 confirmations, so there is no sign-in capacity |

### Resource use at the sustained loads

Means across the 10 runs at each sustained load.

| Workload | Server CPU busy | CPU steal | Server memory used | Raven CPU, peak memory | ThunderID CPU, time throttled | Load generator CPU |
|---|---|---|---|---|---|---|
| Mail flow, 16,600 messages per hour | 34% | 13% | 3.6 GB | 0.19 CPU, 0.68 GB | 0.26 CPU, 11% | 9% |
| Mail apps over IMAP, 203 | 30% | 13% | 3.5 GB | 0.25 CPU, 0.38 GB | 0.04 CPU, 1% | 3% |
| Outbound relay, 11,200 messages per hour | 24% | 6% | 3.3 GB | 0.08 CPU, 0.14 GB | 0.31 CPU, 15% | 9% |

CPU steal is the share of time the VPS's host held back the server's vCPUs. It reached 22% in single runs. On dedicated CPUs, the numbers may be higher.

## Limits of the numbers

- They are for one hardware profile, 4 shared vCPUs and 16 GB, on one provider. A different CPU model or provider can give different numbers.
- Rspamd was off, so spam and malware filtering add time not measured here.
- The mailboxes were seeded with simple messages, all of about the same size, and recipients were chosen evenly. Real mailboxes and traffic are less uniform.
- ThunderID, Raven and SeaweedFS ran with higher resource limits than the chart's defaults.
- Nextcloud, Tuwunel and backups were off, so they took no CPU or memory.
- Each workload was measured alone.
- The numbers are for chart 0.7.0 and Raven v0.9.1. Later releases can differ.

Phase 2 of [#526](https://github.com/OpenGovMail/OpenGovMail/issues/526) adds realistic traffic, Rspamd, a 2 vCPU profile and failure tests. Phase 3 adds a long-run test and a backup during load.

## Reproduce the numbers

The load test is in [test/load](../../test/load/README.md). The scripts that provision the users, run the campaign and analyse the results are in review in [#564](https://github.com/OpenGovMail/OpenGovMail/pull/564) and [#568](https://github.com/OpenGovMail/OpenGovMail/pull/568). Once they're merged, the campaign's README explains how to run it on your own pair of machines.
