import React from 'react';
import Link from '@docusaurus/Link';

const Check = () => (
  <svg className="b-check" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m5 12 5 5L20 7" /></svg>
);

function Tile({to, className = '', eyebrow, title, body, children}) {
  return (
    <Link to={to} className={`bento__tile ${className}`}>
      <div className="bento__visual" aria-hidden="true">{children}</div>
      <div className="bento__text">
        {eyebrow && <span className="bento__eyebrow">{eyebrow}</span>}
        <h3>{title}</h3>
        <p>{body}</p>
      </div>
    </Link>
  );
}

/* Email: how the parts of the mail server send and receive a message. */
function MailFlow() {
  // A box with the role on top and the component that fills it below.
  const Box = ({x, y, w = 116, h = 46, title, sub, variant = ''}) => (
    <g className={`arch-box ${variant}`}>
      <rect x={x} y={y} width={w} height={h} rx="10" />
      <text className="arch-box__title" x={x + w / 2} y={y + (sub ? h / 2 - 2 : h / 2 + 4)}>{title}</text>
      {sub && <text className="arch-box__sub" x={x + w / 2} y={y + h / 2 + 12}>{sub}</text>}
    </g>
  );
  const Edge = ({d, kind, both = false}) => (
    <path className={`arch-edge arch-edge--${kind}`} d={d}
      markerEnd={`url(#arch-arrow-${kind})`} markerStart={both ? `url(#arch-arrow-${kind})` : undefined} />
  );
  const Label = ({x, y, children, anchor = 'middle'}) => (
    <text className="arch-label" x={x} y={y} textAnchor={anchor}>{children}</text>
  );

  return (
    <svg className="arch" viewBox="0 0 634 400" role="img"
      aria-label="Mail sent from a mail app goes through the MSA and MTA. Mail received goes through the MTA, MDA, storage and MRA to the mail app. ThunderID checks sign-ins.">
      <defs>
        {['send', 'recv', 'both'].map((k) => (
          <marker key={k} id={`arch-arrow-${k}`} viewBox="0 0 10 10" refX="8.5" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path className={`arch-arrow arch-arrow--${k}`} d="M0 0 L10 5 L0 10 z" />
          </marker>
        ))}
      </defs>

      {/* The OpenGovMail installation, and the mail server inside it. */}
      <rect className="arch-region arch-region--instance" x="150" y="86" width="478" height="308" rx="16" />
      <text className="arch-region__label" x="616" y="104" textAnchor="end">OpenGovMail</text>
      <rect className="arch-region arch-region--server" x="166" y="114" width="306" height="270" rx="12" />
      <text className="arch-region__label arch-region__label--muted" x="178" y="376">Mail server</text>

      {/* Outside the installation. */}
      <Box x={10} y={218} w={110} title="Mail app" sub="your client" variant="arch-box--ghost" />
      <Box x={180} y={8} w={100} h={38} title="DNS" variant="arch-box--ghost" />
      <Box x={318} y={8} w={150} h={38} title="Other mail servers" variant="arch-box--ghost" />

      {/* The mail server. */}
      <Box x={180} y={140} title="MTA" sub="Postfix" variant="arch-box--accent" />
      <Box x={180} y={232} title="MSA" sub="Postfix" />
      <Box x={342} y={140} title="MDA" sub="Raven" variant="arch-box--accent" />
      <Box x={342} y={232} title="MRA" sub="Raven" />
      <Box x={342} y={324} title="SASL" sub="Raven" />

      {/* Next to the mail server. */}
      <Box x={492} y={124} w={128} title="Identity" sub="ThunderID" />
      <Box x={492} y={212} w={110} h={70} title="Storage" sub="SQLite, SeaweedFS" />

      {/* Sending. */}
      <Edge kind="send" d="M120 255 H178" />
      <Label x={149} y={248}>SMTP</Label>
      <Edge kind="send" d="M238 232 V188" />
      <Label x={244} y={214} anchor="start">queue</Label>
      <Edge kind="send" d="M238 278 V347 H340" />
      <Label x={290} y={341}>auth</Label>
      <Edge kind="send" d="M458 347 H612 V172" />

      {/* Both ways. */}
      <Edge kind="both" both d="M220 48 V138" />
      <Label x={226} y={98} anchor="start">lookup</Label>
      <Edge kind="both" both d="M262 138 V70 H393 V48" />
      <Label x={330} y={64}>SMTP</Label>

      {/* Receiving. */}
      <Edge kind="recv" d="M296 163 H340" />
      <Label x={319} y={157}>LMTP</Label>
      <Edge kind="recv" both d="M492 147 H400 V138" />
      <Label x={448} y={141}>mailbox</Label>
      <Edge kind="recv" d="M458 158 H476 V236 H490" />
      <Label x={481} y={198} anchor="start">save</Label>
      <Edge kind="recv" both d="M400 186 V230" />
      <Edge kind="recv" d="M492 262 H460" />
      <Edge kind="recv" d="M380 278 V302 H65 V266" />
      <Label x={150} y={296}>IMAP</Label>

      {/* Legend. */}
      <g className="arch-legend" transform="translate(12 330)">
        <circle className="arch-dot--send" cx="5" cy="5" r="5" /><text x="16" y="9">Sending</text>
        <circle className="arch-dot--recv" cx="5" cy="25" r="5" /><text x="16" y="29">Receiving</text>
        <circle className="arch-dot--both" cx="5" cy="45" r="5" /><text x="16" y="49">Both</text>
      </g>
    </svg>
  );
}

function Chat() {
  return (
    <div className="b-chat">
      <div className="b-bubble b-bubble--in"><em>@bob:example.com</em>Is the new server ready?</div>
      <div className="b-bubble b-bubble--out">Yes, chat runs on our own domain now.</div>
      <div className="b-bubble b-bubble--in b-typing"><i /><i /><i /></div>
    </div>
  );
}

function SignIn() {
  return (
    <div className="b-signin">
      <div className="b-signin__card">
        <div className="b-signin__brand">ThunderID</div>
        <div className="b-signin__field">alice@example.com</div>
        <div className="b-signin__field b-signin__field--pw">••••••••••</div>
        <div className="b-signin__btn">Sign in</div>
      </div>
      <div className="b-signin__apps">
        {['Mail', 'Chat', 'Files', 'Calendar'].map((a) => (
          <span key={a}><Check />{a}</span>
        ))}
      </div>
    </div>
  );
}

function Calendar() {
  const days = ['M', 'T', 'W', 'T', 'F'];
  return (
    <div className="b-cal">
      {days.map((d, i) => (
        <div key={i} className="b-cal__col">
          <span>{d}</span>
          {i === 0 && <div className="b-ev b-ev--p" style={{height: '38%'}}>Stand-up</div>}
          {i === 1 && <div className="b-ev b-ev--a" style={{marginTop: '30%', height: '30%'}}>Review</div>}
          {i === 2 && <div className="b-ev b-ev--p" style={{marginTop: '12%', height: '50%'}}>Planning</div>}
          {i === 4 && <div className="b-ev b-ev--a" style={{marginTop: '40%', height: '28%'}}>Talk</div>}
        </div>
      ))}
    </div>
  );
}

function Backups() {
  return (
    <div className="b-backup">
      {['Mailboxes', 'Attachments', 'DKIM keys', 'Users'].map((x) => (
        <div key={x} className="b-backup__row"><Check />{x}</div>
      ))}
      <div className="b-backup__dest">
        <span className="b-lock">restic</span>
        <span className="b-backup__arrow">→</span>
        <span>S3-compatible storage</span>
      </div>
    </div>
  );
}

function Dns() {
  const rows = [['MX', 'mail.example.com'], ['SPF', 'v=spf1 ip4:12.34.56.78'], ['DKIM', 'mail._domainkey'], ['DMARC', 'p=quarantine']];
  return (
    <div className="b-dns">
      {rows.map(([t, v]) => (
        <div key={t} className="b-dns__row">
          <span className="b-dns__type">{t}</span>
          <code>{v}</code>
          <Check />
        </div>
      ))}
    </div>
  );
}

const STACK = ['Postfix', 'Rspamd', 'OpenDKIM', 'Raven', 'Tuwunel', 'Nextcloud', 'ThunderID', 'Valkey', 'SeaweedFS', 'Unbound'];

export default function Bento() {
  return (
    <section className="ogm-section bento-section">
      <div className="container">
        <span className="ogm-eyebrow">What you get</span>
        <h2>Everything your organization needs to communicate</h2>
        <p className="ogm-section__lead">Each service runs in your cluster, under your domain, with your data.</p>

        <div className="bento">
          <Tile to="/docs/concepts/architecture" className="bento--email" eyebrow="Email"
            title="Mail that you run yourself"
            body="Postfix sends and receives, with Rspamd filtering spam and OpenDKIM signing. Raven delivers and stores every mailbox and serves IMAP, and ThunderID checks each sign-in.">
            <MailFlow />
          </Tile>

          <Tile to="/docs/how-to/enable-collaboration" className="bento--chat" eyebrow="Chat"
            title="Matrix chat on your domain"
            body="Tuwunel gives each user a Matrix ID. Chat in Element or any Matrix app.">
            <Chat />
          </Tile>

          <Tile to="/docs/concepts/identity-and-users" className="bento--signin" eyebrow="Identity"
            title="One sign-in for everything"
            body="ThunderID holds the accounts. An email address and an account are the same thing.">
            <SignIn />
          </Tile>

          <Tile to="/docs/installation-guide" className="bento--helm bento__tile--vivid"
            eyebrow="Install" title="One Helm chart" body="Install, upgrade and roll back the whole platform with Helm.">
            <div className="b-stat">
              <div className="b-stat__num">1</div>
              <div className="b-stat__label">chart<br /><b>10 services</b></div>
            </div>
          </Tile>

          <Tile to="/docs/user-guide" className="bento--cal" eyebrow="Collaboration"
            title="Calendars and files" body="Nextcloud adds calendars, contacts, files and Talk calls.">
            <Calendar />
          </Tile>

          <Tile to="/docs/concepts/backups" className="bento--backup" eyebrow="Backups"
            title="Daily, encrypted backups" body="Each run encrypts the data with restic and sends it off the node.">
            <Backups />
          </Tile>

          <Tile to="/docs/reference/hostnames-and-ports" className="bento--dns" eyebrow="Deliverability"
            title="Your domain, trusted" body="DKIM, SPF and DMARC tell other mail servers your mail is genuine.">
            <Dns />
          </Tile>

          <Tile to="/docs/reference/technology-stack" className="bento--oss" eyebrow="Open source"
            title="Built from open source servers" body="Licensed under the Apache License 2.0. Every component is open source.">
            <div className="b-cloud">
              {STACK.map((s, i) => <span key={s} style={{'--i': i}}>{s}</span>)}
            </div>
          </Tile>
        </div>
      </div>
    </section>
  );
}
