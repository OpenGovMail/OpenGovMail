# Postfix Helm chart

[Postfix](https://www.postfix.org/) receives mail on port 25, accepts mail from signed-in users on port 587, and delivers local mail to Raven over LMTP. It runs Rspamd and OpenDKIM as milters. The umbrella chart installs it; set its values under `postfix:` in your values file.

## Configuration

Key values:

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `image.repository` | string | `ghcr.io/opengovmail/opengovmail-smtp` | Image repository |
| `image.tag` | string | `0.7.0` | Image tag |
| `hostPort.enabled` | bool | `true` | Bind ports 25 and 587 on the node, so Postfix sees the real client address |
| `clientLimits.connectionRate` | int | `10` | Connections one client address may open per `rateTimeUnit` (`smtpd_client_connection_rate_limit`). `0` turns it off |
| `clientLimits.messageRate` | int | `100` | Messages one client address may send per `rateTimeUnit` (`smtpd_client_message_rate_limit`). `0` turns it off |
| `clientLimits.recipientRate` | int | `200` | Recipients one client address may send to per `rateTimeUnit` (`smtpd_client_recipient_rate_limit`). `0` turns it off |
| `clientLimits.connectionCount` | int | `20` | Connections one client address may hold open at once (`smtpd_client_connection_count_limit`). `0` turns it off |
| `clientLimits.rateTimeUnit` | string | `60s` | The period the rate limits count over (`anvil_rate_time_unit`) |
| `clientLimits.exceptions` | list | `[]` | Client networks or addresses exempt from all the limits above (`smtpd_client_event_limit_exceptions`) |

## Client limits

Postfix counts connections, messages and recipients for each client address. A client over a limit gets a 421 or 450 reply and has to retry later. The defaults suit a small installation and protect it from a single misbehaving sender.

To exempt a trusted client, such as a load generator, list its address:

```yaml
postfix:
  clientLimits:
    exceptions:
      - 12.34.56.78/32
```

`127.0.0.0/8`, the value of `mynetworks`, stays exempt. An exempt client still can't relay mail: relaying needs `mynetworks` or a sign-in. Don't add a client to `mynetworks` to exempt it, because that would let it relay.
