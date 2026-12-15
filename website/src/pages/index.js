import React from 'react';
import Link from '@docusaurus/Link';
import Layout from '@theme/Layout';
import Bento from '@site/src/components/Bento';

const Icon = ({children}) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {children}
  </svg>
);

const ICONS = {
  mail: <Icon><rect x="2" y="4" width="20" height="16" rx="2" /><path d="m22 7-10 6L2 7" /></Icon>,
  chat: <Icon><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" /><path d="M8 9h8M8 13h5" /></Icon>,
  calendar: <Icon><rect x="3" y="4" width="18" height="18" rx="2" /><path d="M16 2v4M8 2v4M3 10h18M8 14h.01M12 14h.01M16 14h.01M8 18h.01M12 18h.01" /></Icon>,
  shield: <Icon><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="m9 12 2 2 4-4" /></Icon>,
  database: <Icon><ellipse cx="12" cy="5" rx="9" ry="3" /><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5" /><path d="M3 12c0 1.66 4 3 9 3s9-1.34 9-3" /></Icon>,
  box: <Icon><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><path d="M3.27 6.96 12 12.01l8.73-5.05M12 22.08V12" /></Icon>,
  arrow: <Icon><path d="M5 12h14M12 5l7 7-7 7" /></Icon>,
  book: <Icon><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V2H6.5A2.5 2.5 0 0 0 4 4.5v15z" /><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5" /></Icon>,
};

const STEPS = [
  {title: 'Prepare the server', body: 'Add the DNS records, then install k3s, Helm and cert-manager.'},
  {title: 'Install the chart', body: 'Write a values file and install OpenGovMail with one helm install.'},
  {title: 'Send your first email', body: 'Create a user, connect a mail app and test the delivery.'},
];

function Terminal() {
  return (
    <div className="ogm-terminal" aria-label="Example install command">
      <div className="ogm-terminal__bar">
        <span /><span /><span />
        <em>~/opengovmail</em>
      </div>
      <pre>
        <span className="t-c"># Install OpenGovMail from the OCI registry</span>{'\n'}
        <span className="t-p">$ </span><span className="t-k">helm install</span> opengovmail \{'\n'}
        {'    '}oci://ghcr.io/opengovmail/charts/opengovmail \{'\n'}
        {'    '}--version <span className="t-s">&lt;version&gt;</span> \{'\n'}
        {'    '}-f <span className="t-s">~/my-values.yaml</span>{'\n'}
        {'\n'}
        <span className="t-ok">NAME: opengovmail</span>{'\n'}
        <span className="t-ok">STATUS: deployed</span>{'\n'}
        <span className="t-ok">REVISION: 1</span>{'\n'}
      </pre>
    </div>
  );
}

export default function Home() {
  return (
    <Layout title="Documentation" description="Install, run and use OpenGovMail, a self-hosted email and collaboration platform.">
      <div className="ogm-home">
        <header className="ogm-hero">
          <div className="container">
            <div className="ogm-hero__intro">
              <p className="ogm-kicker">
                <span>Open source</span>
                <span className="ogm-kicker__sep" aria-hidden="true" />
                <span>Apache License 2.0</span>
              </p>
              <h1>
                Email and collaboration, <span className="ogm-mark">on your own servers.</span>
              </h1>
              <p className="ogm-hero__lead">
                OpenGovMail brings mail, chat, calendars, files and sign-in together in one Helm chart for Kubernetes.
              </p>
              <div className="ogm-actions">
                <Link className="ogm-btn ogm-btn--primary" to="/docs/quickstart">
                  Start the quickstart {ICONS.arrow}
                </Link>
                <Link className="ogm-btn ogm-btn--ghost" to="/docs">
                  {ICONS.book} Read the docs
                </Link>
              </div>
            </div>
            <div className="ogm-hero__demo">
              <Terminal />
            </div>
          </div>
        </header>

        <Bento />

        <section className="ogm-section ogm-section--alt">
          <div className="container">
            <span className="ogm-eyebrow">Get started</span>
            <h2>From a fresh server to your first email</h2>
            <p className="ogm-section__lead">The quickstart takes approximately one hour. Most of it is waiting for DNS.</p>
            <div className="ogm-steps">
              {STEPS.map((s, i) => (
                <div key={s.title} className="ogm-step">
                  <div className="ogm-step__num">{i + 1}</div>
                  <h3>{s.title}</h3>
                  <p>{s.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="ogm-section">
          <div className="container">
            <div className="ogm-cta">
              <h2>Ready to run your own mail?</h2>
              <p>Follow the quickstart, or read the installation guide for every option.</p>
              <div className="ogm-actions">
                <Link className="ogm-btn ogm-btn--primary" to="/docs/quickstart">Start the quickstart {ICONS.arrow}</Link>
                <Link className="ogm-btn ogm-btn--ghost" to="/docs/installation-guide">Installation guide</Link>
              </div>
            </div>
          </div>
        </section>
      </div>
    </Layout>
  );
}
