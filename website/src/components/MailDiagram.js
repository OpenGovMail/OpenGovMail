import React, {createContext, useContext} from 'react';

// The parts of the mail server and how a message moves between them. The home page shows
// it as it is. The email flow explainer in the docs (EmailFlow) passes the parts and
// connections to highlight for each step, and a moving envelope as children.
//
// Connections, by id. A path runs from its first part to its second; the explainer runs
// it backwards for a message going the other way.
//   submit:   Mail app -> MSA           queue:    MSA -> MTA
//   auth:     MSA -> SASL               idp:      SASL -> Identity
//   dns:      DNS -> MTA                smtp:     MTA -> Other mail servers
//   lmtp:     MTA -> MDA                mailbox:  Identity -> MDA
//   save:     MDA -> Storage            mdamra:   MDA -> MRA
//   retrieve: Storage -> MRA            imap:     MRA -> Mail app
//   imapauth: MRA -> Identity
// The parts to highlight, for the boxes, connections and labels below. Defined at the
// top level, not inside MailDiagram, so React updates them between steps instead of
// replacing them, and their highlight fades in.
const Highlight = createContext(null);

function useOn(kind, id) {
  const hl = useContext(Highlight);
  return hl && hl[kind].has(id) ? ' arch--on' : '';
}

// A box with the role on top and the component that fills it below.
function Box({id, x, y, w = 116, h = 46, title, sub, variant = ''}) {
  const on = useOn('parts', id);
  return (
    <g className={`arch-box ${variant}${on}`}>
      <rect x={x} y={y} width={w} height={h} rx="10" />
      <text className="arch-box__title" x={x + w / 2} y={y + (sub ? h / 2 - 2 : h / 2 + 4)}>{title}</text>
      {sub && <text className="arch-box__sub" x={x + w / 2} y={y + h / 2 + 12}>{sub}</text>}
    </g>
  );
}

function Edge({id, d, kind, both = false}) {
  const on = useOn('edges', id);
  return (
    <path className={`arch-edge arch-edge--${kind}${on}`} d={d} data-edge={id} data-kind={kind}
      markerEnd={`url(#arch-arrow-${kind})`} markerStart={both ? `url(#arch-arrow-${kind})` : undefined} />
  );
}

function Label({edge, x, y, children, anchor = 'middle'}) {
  const on = useOn('edges', edge);
  return <text className={`arch-label${on}`} x={x} y={y} textAnchor={anchor}>{children}</text>;
}

export default function MailDiagram({active, activeEdges, className = '', children}) {
  const flow = !!active;
  const hl = flow ? {parts: active, edges: activeEdges} : null;

  return (
    <Highlight.Provider value={hl}>
      <svg className={`arch${flow ? ' arch--flow' : ''} ${className}`} viewBox="0 0 634 400" role="img"
        aria-label="Mail sent from a mail app goes through the MSA and MTA. Mail received goes through the MTA, MDA, storage and MRA to the mail app. ThunderID checks the passwords of people sending mail and of mail apps reading it.">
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
        <Box id="app" x={10} y={218} w={110} title="Mail app" sub="your client" variant="arch-box--ghost" />
        <Box id="dns" x={180} y={8} w={100} h={38} title="DNS" variant="arch-box--ghost" />
        <Box id="other" x={318} y={8} w={150} h={38} title="Other mail servers" variant="arch-box--ghost" />

        {/* The mail server. */}
        <Box id="mta" x={180} y={140} title="MTA" sub="Postfix" variant="arch-box--accent" />
        <Box id="msa" x={180} y={232} title="MSA" sub="Postfix" />
        <Box id="mda" x={342} y={140} title="MDA" sub="Raven" variant="arch-box--accent" />
        <Box id="mra" x={342} y={232} title="MRA" sub="Raven" />
        <Box id="sasl" x={342} y={324} title="SASL" sub="Raven" />

        {/* Next to the mail server. */}
        <Box id="idp" x={492} y={124} w={128} title="Identity" sub="ThunderID" />
        <Box id="storage" x={492} y={212} w={110} h={70} title="Storage" sub="SQLite, SeaweedFS" />

        {/* Sending. */}
        <Edge id="submit" kind="send" d="M120 255 H178" />
        <Label edge="submit" x={149} y={248}>SMTP</Label>
        <Edge id="queue" kind="send" d="M238 232 V188" />
        <Label edge="queue" x={244} y={214} anchor="start">queue</Label>
        <Edge id="auth" kind="send" d="M238 278 V347 H340" />
        <Label edge="auth" x={290} y={341}>auth</Label>
        <Edge id="idp" kind="send" d="M458 347 H612 V172" />

        {/* Both ways. */}
        <Edge id="dns" kind="both" both d="M220 48 V138" />
        <Label edge="dns" x={226} y={98} anchor="start">lookup</Label>
        <Edge id="smtp" kind="both" both d="M262 138 V70 H393 V48" />
        <Label edge="smtp" x={330} y={64}>SMTP</Label>

        {/* Receiving. */}
        <Edge id="lmtp" kind="recv" d="M296 163 H340" />
        <Label edge="lmtp" x={319} y={157}>LMTP</Label>
        <Edge id="mailbox" kind="recv" both d="M490 146 H460" />
        <Label edge="mailbox" x={475} y={134}>mailbox</Label>
        <Edge id="save" kind="recv" d="M458 158 H476 V236 H490" />
        <Label edge="save" x={481} y={184} anchor="start">save</Label>
        <Edge id="mdamra" kind="recv" both d="M400 186 V230" />
        <Edge id="retrieve" kind="recv" d="M492 262 H460" />
        <Edge id="imapauth" kind="recv" d="M458 244 H468 V196 H548 V172" />
        <Label edge="imapauth" x={524} y={190}>auth</Label>
        <Edge id="imap" kind="recv" d="M380 278 V302 H65 V266" />
        <Label edge="imap" x={150} y={296}>IMAP</Label>

        {/* Legend. */}
        <g className="arch-legend" transform="translate(12 330)">
          <circle className="arch-dot--send" cx="5" cy="5" r="5" /><text x="16" y="9">Sending</text>
          <circle className="arch-dot--recv" cx="5" cy="25" r="5" /><text x="16" y="29">Receiving</text>
          <circle className="arch-dot--both" cx="5" cy="45" r="5" /><text x="16" y="49">Both</text>
        </g>

        {children}
      </svg>
    </Highlight.Provider>
  );
}
