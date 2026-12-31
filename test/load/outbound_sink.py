#!/usr/bin/env python3
# outbound_sink.py - The outside mail server for remote.test, run on the load generator
"""
Accepts mail for remote.test on port 25, as another domain's mail server would,
and keeps none of it. For each message it records when it arrived, its load
test token and whether its DKIM signature verifies, in one CSV row that the
load test reads as it runs.

Run it on the load generator before a test with OutboundSender, as root or with
a --port that CoreDNS points to. README.md describes the setup:

    sudo .venv/bin/python outbound_sink.py --dkim-key test_data/dkim.txt
"""
import argparse
import asyncio
import csv
import logging
import os
import re
import signal
import ssl
import time

import dkim
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import SMTP

import config
from delivery import SINK_COLUMNS, token_in

logger = logging.getLogger("outbound_sink")

DOMAIN = "remote.test"


def read_dkim_key(path):
    """
    (selector, record) from an opendkim-genkey file, such as mail.txt:
    mail._domainkey IN TXT ( "v=DKIM1; h=sha256; k=rsa; " "p=MIIB..." )
    """
    with open(path, encoding="utf-8") as f:
        text = f.read()
    selector = text.split(None, 1)[0].split("._domainkey", 1)[0] if text.strip() else ""
    record = "".join(re.findall(r'"([^"]*)"', text))
    if not selector or "p=" not in record:
        raise ValueError(f"{path} isn't a DKIM key record, such as OpenDKIM's mail.txt")
    return selector, record.encode()


def key_lookup(selector, record):
    """A dkimpy dnsfunc that answers <selector>._domainkey.<any domain> with record."""
    prefix = f"{selector}._domainkey.".lower()

    def dnsfunc(name, timeout=5):
        name = name.decode() if isinstance(name, bytes) else name
        return record if name.lower().startswith(prefix) else None

    return dnsfunc


def check_dkim(message, dnsfunc=None):
    """("pass", ""), ("fail", reason) or ("none", "") for a message's DKIM signature."""
    head = message.split(b"\r\n\r\n", 1)[0]
    if not re.search(rb"^DKIM-Signature:", head, re.I | re.M):
        return "none", ""
    try:
        verifier = dkim.DKIM(message, logger=logging.getLogger("dkim.quiet"))
        ok = verifier.verify(dnsfunc=dnsfunc) if dnsfunc else verifier.verify()
    except Exception as e:  # noqa: BLE001 - dkimpy raises many kinds; all mean it doesn't verify
        return "fail", f"{type(e).__name__}: {e}"
    return ("pass", "") if ok else ("fail", "the signature doesn't match the message")


class ArrivalLog:
    """Appends one row per message, flushed at once so the load test sees it."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        new = not os.path.exists(path) or os.path.getsize(path) == 0
        self.file = open(path, "a", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        if new:
            self.writer.writerow(SINK_COLUMNS)
            self.file.flush()
        self.path = path

    def write(self, arrived, token, result, error, size, client):
        self.writer.writerow((f"{arrived:.6f}", token or "", result, error, size, client))
        self.file.flush()

    def close(self):
        self.file.close()


class Sink:
    def __init__(self, log, dnsfunc=None):
        self.log = log
        self.dnsfunc = dnsfunc
        self.counts = {"pass": 0, "fail": 0, "none": 0}

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        if not address.lower().endswith("@" + DOMAIN):
            return f"550 5.1.1 This server only takes mail for {DOMAIN}"
        envelope.rcpt_tos.append(address)
        return "250 2.1.5 Ok"

    async def handle_DATA(self, server, session, envelope):
        arrived = time.time()  # the moment the whole message is in
        message = envelope.original_content or envelope.content
        loop = asyncio.get_running_loop()
        result, error = await loop.run_in_executor(None, check_dkim, message, self.dnsfunc)
        self.counts[result] += 1
        client = session.peer[0] if session.peer else ""
        self.log.write(arrived, token_in(message), result, error, len(message), client)
        if result != "pass":
            logger.warning("DKIM %s from %s: %s", result, client, error or "no signature")
        return "250 2.0.0 Ok: kept nowhere"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--listen", default="0.0.0.0", help="address to listen on (default: all)")
    parser.add_argument("--port", type=int, default=25, help="port to listen on (default: 25)")
    parser.add_argument("--log", default=str(config.sink_log()),
                        help="the CSV file of arrivals (default: LOAD_TEST_SINK_LOG, or results/sink/arrivals.csv here)")
    parser.add_argument("--dkim-key", help="OpenDKIM's public key record, such as mail.txt; "
                                           "without it, keys are looked up in DNS")
    parser.add_argument("--tls-cert", help="a certificate to offer STARTTLS with, as other servers do")
    parser.add_argument("--tls-key", help="the certificate's private key")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    dnsfunc = key_lookup(*read_dkim_key(args.dkim_key)) if args.dkim_key else None
    tls = None
    if args.tls_cert:
        tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        tls.load_cert_chain(args.tls_cert, args.tls_key)

    log = ArrivalLog(args.log)
    sink = Sink(log, dnsfunc)

    class SinkController(Controller):
        def factory(self):
            return SMTP(self.handler, hostname=f"sink.{DOMAIN}", tls_context=tls,
                        data_size_limit=50 * 1024 * 1024)

    controller = SinkController(sink, hostname=args.listen, port=args.port)
    controller.start()
    logger.info("Taking mail for %s on %s:%d%s, logging to %s", DOMAIN, args.listen, args.port,
                " with STARTTLS" if tls else "", log.path)

    stop = asyncio.Event()

    async def wait():
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await stop.wait()

    asyncio.run(wait())
    controller.stop()
    log.close()
    logger.info("Stopped. DKIM pass %(pass)d, fail %(fail)d, no signature %(none)d", sink.counts)


if __name__ == "__main__":
    main()
