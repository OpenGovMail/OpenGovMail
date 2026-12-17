import React, {useEffect, useId, useRef, useState} from 'react';
import MailDiagram from '@site/src/components/MailDiagram';
import styles from './styles.module.css';

// Stories told on the diagram from the home page (MailDiagram). Each step names the
// connections the message travels in order ("-" runs a connection backwards), the parts
// to highlight, and what happens.
const STORIES = [
  {
    id: 'receive',
    name: 'Receiving an email',
    who: 'Someone outside writes to amaya@example.com.',
    steps: [
      {e: ['-smtp'], h: ['other', 'mta'],
        t: 'Another mail server connects to Postfix, the MTA, on port 25 with a message for amaya@example.com.'},
      {e: [], h: ['mta'],
        t: 'If spam filtering is turned on, Postfix has Rspamd score the message through a milter before it accepts it. Rspamd is off by default.'},
      {e: ['-mailbox', 'mailbox'], h: ['mta', 'mda', 'idp'],
        t: 'Postfix asks Raven whether amaya@example.com has a mailbox. Raven looks up the domain and the user in ThunderID. Postfix rejects mail for addresses that don\'t exist.'},
      {e: ['lmtp'], h: ['mta', 'mda'],
        t: 'Postfix hands the message to Raven, the MDA, over LMTP on port 24.'},
      {e: ['save'], h: ['mda', 'storage'],
        t: 'Raven saves the message in Amaya\'s own SQLite database. Attachments go to SeaweedFS, each stored once and named by its SHA-256 hash.'},
      {e: ['-imap', 'imapauth', '-imapauth', 'retrieve', 'imap'], h: ['app', 'mra', 'idp', 'storage'],
        t: 'Amaya\'s mail app signs in to Raven, the MRA, over IMAP on port 993. Raven checks her password with ThunderID, or checks the ThunderID token her app signed in with, then reads her mailbox and shows her the new message.'},
    ],
  },
  {
    id: 'send',
    name: 'Sending an email',
    who: 'Amaya writes to someone at example.org.',
    steps: [
      {e: ['submit'], h: ['app', 'msa'],
        t: 'Amaya presses Send. Her mail app submits the message to Postfix, the MSA, on port 587.'},
      {e: ['auth', 'idp'], h: ['msa', 'sasl', 'idp'],
        t: 'Postfix checks her password over SASL with Raven, and Raven checks it with ThunderID. Only signed-in users can send.'},
      {e: ['queue'], h: ['msa', 'mta'],
        t: 'Postfix signs the message with OpenDKIM, so the receiving server can check that it comes from example.com, and queues it.'},
      {e: ['-dns', 'dns'], h: ['mta', 'dns'],
        t: 'Postfix looks up the MX record of example.org in DNS to find the server that takes its mail.'},
      {e: ['smtp'], h: ['mta', 'other'],
        t: 'Postfix connects to that server on port 25 and delivers the message, over TLS when the server offers it.'},
      {e: ['-imap', '-retrieve'], h: ['app', 'mra', 'storage'],
        t: 'Amaya\'s mail app keeps a copy in her Sent folder over IMAP, and Raven saves it in her mailbox.'},
    ],
  },
  {
    id: 'group',
    name: 'Writing to a group',
    who: 'Someone writes to finance@example.com, a group in ThunderID.',
    steps: [
      {e: ['-smtp'], h: ['other', 'mta'],
        t: 'A message for finance@example.com reaches Postfix.'},
      {e: ['-mailbox'], h: ['mta', 'mda', 'idp'],
        t: 'Postfix asks Raven who finance@example.com is. Raven finds the Finance group in ThunderID.'},
      {e: ['mailbox'], h: ['idp', 'mda', 'mta'],
        t: 'ThunderID answers with the members of the group, and Postfix addresses the message to each of them.'},
      {e: ['lmtp', 'save'], h: ['mta', 'mda', 'storage'],
        t: 'Postfix hands Raven a copy for each member over LMTP, and Raven saves each copy in that member\'s own mailbox.'},
      {e: [], h: ['idp'],
        t: 'Group membership lives in ThunderID. Add or remove someone in the group and their mail follows. There is no mailing list to keep up to date.'},
    ],
  },
];

const HOP_MS = 900;
const STEP_PAUSE_MS = 2800;

export default function EmailFlow() {
  const [story, setStory] = useState(0);
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [paused, setPaused] = useState(false); // stopped partway through a step by Pause
  const [run, setRun] = useState(0); // bumps to replay the envelope for the same step
  const figureRef = useRef(null);
  const packetRef = useRef(null);
  const tabRefs = useRef([]);
  // Read by the running animation, so that Play and Pause don't restart it.
  const playingRef = useRef(playing);
  const pausedRef = useRef(paused);
  const movingRef = useRef(false);
  playingRef.current = playing;
  pausedRef.current = paused;
  const id = useId();

  const s = STORIES[story];
  const current = s.steps[step];
  const last = step === s.steps.length - 1;
  const active = new Set(current.h);
  const activeEdges = new Set(current.e.map((e) => e.replace('-', '')));

  const advance = () => {
    if (!last) setStep(step + 1);
    else setPlaying(false);
  };

  // Move the envelope along this step's connections, then go on to the next step while
  // playing. While paused, the envelope holds its place.
  useEffect(() => {
    const figure = figureRef.current;
    const dot = packetRef.current;
    if (!figure || !dot) return undefined;
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let raf = 0;
    let timer = 0;
    const done = () => {
      movingRef.current = false;
      if (!playingRef.current) return;
      timer = window.setTimeout(() => {
        if (playingRef.current) advance();
      }, STEP_PAUSE_MS);
    };
    const hops = current.e;
    if (!hops.length || reduce) {
      dot.setAttribute('transform', 'translate(-40 -40)');
      done();
      return () => window.clearTimeout(timer);
    }
    movingRef.current = true;
    let n = 0;
    let t0 = 0;
    let prev = 0;
    const frame = (ts) => {
      if (pausedRef.current) {
        if (t0) t0 += ts - prev; // don't count the time spent paused
        prev = ts;
        raf = window.requestAnimationFrame(frame);
        return;
      }
      prev = ts;
      if (!t0) t0 = ts;
      const hop = hops[n];
      const back = hop.startsWith('-');
      const path = figure.querySelector(`[data-edge="${hop.replace('-', '')}"]`);
      if (!path) return;
      dot.setAttribute('class', `${styles.packet} ${styles[path.dataset.kind]}`);
      const len = path.getTotalLength();
      let f = Math.min(1, (ts - t0) / HOP_MS);
      f = f < 0.5 ? 2 * f * f : 1 - (-2 * f + 2) ** 2 / 2;
      const pt = path.getPointAtLength(len * (back ? 1 - f : f));
      dot.setAttribute('transform', `translate(${pt.x} ${pt.y})`);
      if (ts - t0 >= HOP_MS) {
        n += 1;
        t0 = 0;
        if (n >= hops.length) {
          done();
          return;
        }
      }
      raf = window.requestAnimationFrame(frame);
    };
    raf = window.requestAnimationFrame(frame);
    return () => {
      window.cancelAnimationFrame(raf);
      window.clearTimeout(timer);
    };
    // Only a new step or a replay restarts the envelope; Play and Pause act through the refs.
  }, [story, step, run]);

  const goTo = (i) => {
    setPlaying(false);
    setPaused(false);
    setStep(i);
    setRun((r) => r + 1);
  };

  const pickStory = (i) => {
    setStory(i);
    setStep(0);
    setPlaying(false);
    setPaused(false);
    setRun((r) => r + 1);
  };

  const togglePlay = () => {
    if (playing) {
      setPlaying(false);
      setPaused(true);
      return;
    }
    if (paused) {
      // Carry on from where the envelope stopped. If it had finished the step, go on.
      setPaused(false);
      setPlaying(true);
      if (!movingRef.current) advance();
      return;
    }
    if (last) setStep(0);
    setPlaying(true);
    setRun((r) => r + 1);
  };

  const onKeyDown = (e) => {
    if (e.key === 'ArrowRight' && !last) goTo(step + 1);
    if (e.key === 'ArrowLeft' && step > 0) goTo(step - 1);
  };

  // Arrow keys on the story tabs switch stories, as in any tab list, not steps.
  const onTabKeyDown = (e) => {
    const n = STORIES.length;
    const next = {ArrowRight: (story + 1) % n, ArrowLeft: (story - 1 + n) % n, Home: 0, End: n - 1}[e.key];
    if (next === undefined) return;
    e.preventDefault();
    e.stopPropagation();
    pickStory(next);
    tabRefs.current[next]?.focus();
  };

  return (
    <div className={styles.root} onKeyDown={onKeyDown}>
      <div className={styles.tabs} role="tablist" aria-label="Stories" onKeyDown={onTabKeyDown}>
        {STORIES.map((st, i) => (
          <button key={st.id} ref={(el) => { tabRefs.current[i] = el; }} type="button" role="tab"
            id={`${id}-tab-${i}`} aria-selected={i === story} aria-controls={`${id}-panel`}
            tabIndex={i === story ? 0 : -1} className={styles.tab} onClick={() => pickStory(i)}>
            {st.name}
          </button>
        ))}
      </div>

      <figure ref={figureRef} className={styles.figure}>
        <div className={styles.scroll}>
          <MailDiagram active={active} activeEdges={activeEdges}>
            <g ref={packetRef} className={styles.packet} transform="translate(-40 -40)" aria-hidden="true">
              <rect x="-9" y="-6.5" width="18" height="13" rx="2.5" />
              <path d="M-9 -5.5 L0 1 L9 -5.5" />
            </g>
          </MailDiagram>
        </div>
      </figure>

      <section className={styles.panel} id={`${id}-panel`} role="tabpanel" aria-labelledby={`${id}-tab-${story}`}>
        <div className={styles.panelHead}>
          <p className={styles.count}>Step {step + 1} of {s.steps.length}</p>
          <ol className={styles.steps}>
            {s.steps.map((st, i) => (
              <li key={i}>
                <button type="button" aria-label={`Step ${i + 1}`} title={st.t} aria-current={i === step ? 'step' : undefined} onClick={() => goTo(i)}>
                  {i + 1}
                </button>
              </li>
            ))}
          </ol>
          <div className={styles.controls}>
            <button type="button" aria-label="Previous step" disabled={step === 0} onClick={() => goTo(step - 1)}>←</button>
            <button type="button" className={styles.play} onClick={togglePlay}>
              {playing ? 'Pause' : !paused && last && step > 0 ? 'Replay' : 'Play'}
            </button>
            <button type="button" aria-label="Next step" disabled={last} onClick={() => goTo(step + 1)}>→</button>
          </div>
        </div>
        <p className={styles.who}>{s.who}</p>
        <p className={styles.caption} aria-live="polite">{current.t}</p>
      </section>
    </div>
  );
}
