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

/* Email: the path a message takes through the stack. */
function MailFlow() {
  const Node = ({name, role, accent}) => (
    <div className={`b-node${accent ? ' b-node--accent' : ''}`}><b>{name}</b><span>{role}</span></div>
  );
  return (
    <div className="b-flow">
      <div className="b-flow__row">
        <div className="b-node b-node--ghost"><b>Internet</b><span>SMTP</span></div>
        <div className="b-flow__line" />
        <Node name="Postfix" role="receives and sends" accent />
      </div>
      <div className="b-flow__split">
        <Node name="Rspamd" role="spam check" />
        <Node name="OpenDKIM" role="signs" />
      </div>
      <div className="b-flow__row">
        <Node name="Raven" role="mail store" accent />
        <div className="b-flow__line" />
        <div className="b-node b-node--ghost"><b>Mail app</b><span>IMAP</span></div>
      </div>
      <div className="b-mail">
        <div className="b-mail__avatar">A</div>
        <div className="b-mail__body">
          <b>alice@example.com</b>
          <span>Delivered, signed and filtered</span>
        </div>
        <Check />
      </div>
    </div>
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
            body="Postfix sends and receives. Rspamd filters spam, OpenDKIM signs, and Raven stores every mailbox and serves IMAP.">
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
