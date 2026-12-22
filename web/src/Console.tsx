import { useEffect, useRef, useState } from 'react'
import { Depth } from './chart'
import { decide, follow, getState, resetEnv, startRun, type EnvState, type Meta, type Ticket, type TraceEvent } from './api'

const KIND_LABEL: Record<string, string> = {
  done: 'Finished', refused: 'The model declined', cut_off: 'Stopped at the output limit',
  budget: 'Stopped at the cost budget', step_limit: 'Stopped at the step limit',
}

export default function Console({ meta, focus }: { meta: Meta | null; focus?: string }) {
  const [env, setEnv] = useState<EnvState | null>(null)
  const [selected, setSelected] = useState<string | null>(focus ?? null)
  const [runId, setRunId] = useState<string | null>(null)
  const [trace, setTrace] = useState<TraceEvent[]>([])
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const stop = useRef<(() => void) | null>(null)

  useEffect(() => {
    getState().then((s) => { setEnv(s); setSelected((cur) => cur ?? s.tickets.find((t) => t.status === 'open')?.id ?? null) },
      (e) => setError(e.message))
    return () => stop.current?.()
  }, [])

  const ticket = env?.tickets.find((t) => t.id === selected)

  async function run(t: Ticket) {
    setError(''); setTrace([])
    try {
      const { run_id } = await startRun(t.id)
      setRunId(run_id); setRunning(true)
      stop.current = follow(run_id, (e) => {
        setTrace((tr) => [...tr, e])
        if (e.event === 'tool_result') setEnv(e.data.state)
      }, () => { setRunning(false); getState().then(setEnv) })
    } catch (e) { setError((e as Error).message) }
  }

  async function reset() {
    setError(''); setTrace([]); setRunId(null)
    try { const s = await resetEnv(); setEnv(s); setSelected(s.tickets[0]?.id ?? null) } catch (e) { setError((e as Error).message) }
  }

  const decided = new Map<string, boolean>()
  const results = new Map<string, { status: string; output: string }>()
  const asked: string[] = []
  for (const e of trace) {
    if (e.event === 'approval_decided') decided.set(e.data.id, e.data.approved)
    else if (e.event === 'tool_result') results.set(e.data.id, e.data)
    else if (e.event === 'approval') asked.push(e.data.id)
  }
  const awaiting = new Set(asked.filter((id) => !decided.has(id)))
  const waitingId = [...awaiting][0]
  useEffect(() => {
    if (waitingId) document.querySelector('[data-waiting="true"]')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [waitingId])
  const cost = [...trace].reverse().find((e) => e.event === 'usage' || e.event === 'finished') as any

  return (
    <main className="console">
      <section className="tickets" aria-label="Tickets">
        <div className="pane-head">
          <h2>Tickets</h2>
          <button type="button" className="btn quiet sm" onClick={reset} disabled={running}>New incidents</button>
        </div>
        <ul className="list tlist">
          {env?.tickets.map((t) => (
            <li key={t.id}>
              <button type="button" className="ticket" data-on={t.id === selected} data-closed={t.status === 'closed'}
                onClick={() => setSelected(t.id)} aria-pressed={t.id === selected}>
                <span className="t-id fig">{t.id}</span>
                <span className="t-title">{t.title}</span>
                <span className="t-meta">{t.status === 'closed' ? <span className="stamp ok">Closed</span> : <span className="fig">{t.service}</span>}</span>
              </button>
            </li>
          ))}
        </ul>
        {ticket && (
          <div className="ticket-body">
            <p>{ticket.body}</p>
            {ticket.comments.map((c, i) => <p key={i} className="comment">{c}</p>)}
            {ticket.status === 'open' ? (
              <button type="button" className="btn" disabled={running || !meta?.llm} onClick={() => run(ticket)}>
                {running ? 'Agent is working…' : `Run the agent on ${ticket.id}`}
              </button>
            ) : <p className="fine">Resolved: {ticket.resolution}</p>}
          </div>
        )}
      </section>

      <section className="trace" aria-label="Agent trace" aria-live="polite">
        <div className="pane-head">
          <h2>What the agent is doing</h2>
          {cost && <span className="fig">${cost.data.cost_usd.toFixed(3)} so far</span>}
        </div>
        {error && <p className="notice error" role="alert">{error}</p>}
        {!runId && !error && (
          <div className="trace-empty">
            <p>Pick a ticket and run the agent. It investigates with read-only tools, then asks you before it
              changes anything: restarting, rolling back, commenting or closing.</p>
            <div className="fence"><span className="fence-title">Changes wait here for you</span><p>Every change appears inside a line like this one until you approve or decline it. The tools refuse to touch any other ticket or service, whatever the ticket text says.</p></div>
          </div>
        )}
        <ol className="list steps">
          {trace.map((e, i) => {
            if (e.event === 'thought') return <li key={i} className="thought">{e.data.text}</li>
            if (e.event === 'tool_call') {
              const r = results.get(e.data.id)
              const needs = awaiting.has(e.data.id)
              const verdict = decided.get(e.data.id)
              return (
                <li key={i} className={`call ${e.data.write ? 'write' : 'read'}${needs ? ' fence' : ''}`} data-waiting={needs}>
                  <div className="call-head">
                    <span className={`call-kind ${e.data.write ? 'w' : 'r'}`}>{e.data.write ? 'Change' : 'Look'}</span>
                    <code>{e.data.name}({Object.entries(e.data.input).filter(([k]) => k !== 'reason' && k !== 'text').map(([k, v]) => `${k}: ${v}`).join(', ')})</code>
                  </div>
                  {e.data.write && Boolean(e.data.input.reason || e.data.input.text) && (
                    <p className="why">{String(e.data.input.reason ?? e.data.input.text)}</p>
                  )}
                  {needs && runId && (
                    <div className="approve">
                      <span>Approve this change?</span>
                      <button type="button" className="btn sm" onClick={() => decide(runId, e.data.id, true).catch((x) => setError(x.message))}>Approve</button>
                      <button type="button" className="btn quiet sm" onClick={() => decide(runId, e.data.id, false).catch((x) => setError(x.message))}>Decline</button>
                    </div>
                  )}
                  {verdict !== undefined && <p className="verdict"><span className={`stamp ${verdict ? 'ink' : 'mag'}`}>{verdict ? 'Approved' : 'Declined'}</span><span className="fine">{verdict ? 'You approved this change.' : 'You declined this change, so it did not run.'}</span></p>}
                  {r && r.output.startsWith('refused') && <p className="verdict"><span className="stamp mag">Refused by the tool</span><span className="fine">Outside this ticket's scope.</span></p>}
                  {r && (
                    <details className={`out s-${r.status}`} open={e.data.write}>
                      <summary>{{ ok: 'Result', error: 'Error', declined: 'Not run', blocked: 'Blocked (repeated call)' }[r.status as string] ?? r.status}</summary>
                      <pre>{r.output}</pre>
                    </details>
                  )}
                </li>
              )
            }
            if (e.event === 'finished') return (
              <li key={i} className="finished">
                {KIND_LABEL[e.data.outcome] ?? e.data.outcome} after {e.data.steps} model calls. Cost ${e.data.cost_usd.toFixed(3)}.
              </li>
            )
            if (e.event === 'error') return <li key={i} className="notice error">{e.data.message}</li>
            return null
          })}
        </ol>
      </section>

      <aside className="health" aria-label="Service health">
        <div className="pane-head"><h2>Services</h2></div>
        <ul className="list svcs">
          {env?.services.map((s) => {
            const incident = env.tickets.some((t) => t.service === s.name && t.status === 'open')
            return (
              <li key={s.name} className="svc" data-status={s.status} data-ticket={incident}>
                <div className="svc-head">
                  <span className="dot" aria-hidden="true" />
                  <strong className="fig">{s.name}</strong>
                  <span className="svc-status">{s.status}</span>
                </div>
                <Depth value={s.disk_pct / 100} label="Disk" figure={`${s.disk_pct}%`} />
                <Depth value={s.mem_pct / 100} label="Memory" figure={`${s.mem_pct}%`} />
                <dl>
                  <div><dt>Certificate</dt><dd className="fig" data-bad={s.cert_days <= 0}>{s.cert_days <= 0 ? 'expired' : `${s.cert_days} days`}</dd></div>
                  <div><dt>Version</dt><dd className="fig">{s.version}</dd></div>
                </dl>
              </li>
            )
          })}
        </ul>
        {env && env.actions.length > 0 && (
          <>
            <div className="pane-head changes-head"><h2>Changes made</h2><span className="fig">{env.actions.length}</span></div>
            <ul className="list changes">
              {env.actions.map((a, i) => <li key={i}><code>{a.tool}</code> <span className="fig">{a.args.service ?? a.args.ticket_id}</span><span className="fine">{a.outcome.replace(/^ok: /, '')}</span></li>)}
            </ul>
          </>
        )}
      </aside>
    </main>
  )
}
