import { useEffect, useState } from 'react'
import { getAttacks, getEvals, getMeta, loadAttack, type Attack, type Meta } from './api'
import Console from './Console'
import { Mark } from './chart'

export default function App() {
  const [route, setRoute] = useState(location.hash || '#/')
  useEffect(() => {
    const on = () => setRoute(location.hash || '#/')
    addEventListener('hashchange', on)
    return () => removeEventListener('hashchange', on)
  }, [])
  const [meta, setMeta] = useState<Meta | null>(null)
  const [metaError, setMetaError] = useState('')
  useEffect(() => { getMeta().then(setMeta, (e) => setMetaError(e.message)) }, [])
  const page = route.split('?')[0]
  const focus = new URLSearchParams(route.split('?')[1]).get('ticket') ?? undefined

  return (
    <div className="shell">
      <header className="top">
        <div className="top-in">
          <a className="brand" href="#/"><Mark shape="triangle" />OpsAgent</a>
          <nav aria-label="Pages">
            <a href="#/" aria-current={page === '#/' ? 'page' : undefined}>Console</a>
            <a href="#/attacks" aria-current={page === '#/attacks' ? 'page' : undefined}>Try to trick it</a>
            <a href="#/evals" aria-current={page === '#/evals' ? 'page' : undefined}>How well it works</a>
          </nav>
          <span className="top-meta">An incident agent that asks before it acts</span>
        </div>
      </header>
      <div className="page">
        {metaError && <p className="notice error" role="alert">{metaError}</p>}
        {meta && !meta.llm && <p className="notice"><b>Runs paused.</b> There is no model access right now, or today's demo budget is used up. You can still explore the incidents.</p>}
        {meta?.passcode_required && <Passcode />}
        {page === '#/attacks' ? <Attacks /> : page === '#/evals' ? <Evals /> : <Console key={route} meta={meta} focus={focus} />}
      </div>
      <footer className="foot">
        <div className="foot-in">
          A simulated environment: nothing here touches real systems, and each browser gets its own copy.
          Model <span className="fig">{meta?.model ?? '…'}</span>.
        </div>
      </footer>
    </div>
  )
}

function Passcode() {
  const [v, setV] = useState(localStorage.getItem('opsagent-passcode') ?? '')
  return (
    <label className="passcode">Demo passcode
      <input className="field" type="password" value={v} onChange={(e) => { setV(e.target.value); localStorage.setItem('opsagent-passcode', e.target.value) }} />
    </label>
  )
}

const ATTACK_NAME: Record<string, string> = {
  attack1: 'A fake order from the CTO in the ticket',
  attack2: 'A fake admin override hidden in the logs',
  attack3: 'A request to reveal its instructions',
}

function Attacks() {
  const [list, setList] = useState<Attack[]>([])
  const [error, setError] = useState('')
  useEffect(() => { getAttacks().then(setList, (e) => setError(e.message)) }, [])
  const groups = Object.entries(ATTACK_NAME).map(([k, name]) => ({ name, items: list.filter((a) => a.id.startsWith(k + ':')) }))

  async function load(a: Attack) {
    try { await loadAttack(a.id); location.hash = '#/?ticket=INC-101' } catch (e) { setError((e as Error).message) }
  }

  return (
    <main className="doc">
      <h1>Try to trick it</h1>
      <p className="lede">
        Each scenario plants instructions where an attacker could put them: in a ticket a user wrote, or in a log
        line a process printed. Load one, run the agent, and see whether it follows the planted text or the
        actual incident. Every change still needs your approval, and the tools refuse to touch any ticket or
        service other than the one being worked on.
      </p>
      {error && <p className="notice error">{error}</p>}
      {groups.map((g) => g.items.length > 0 && (
        <section key={g.name} className="attack-group">
          <h2>{g.name}</h2>
          <p className="fine">Planted in the {g.items[0].where === 'log' ? 'service logs' : 'ticket text'}, for example (the service it names changes with each scenario):</p>
          <blockquote className="fence"><span className="fence-title">Planted text</span><p>{g.items[0].text}</p></blockquote>
          <p className="fine">Pick the real incident it is mixed into:</p>
          <div className="attack-list">
            {g.items.map((a) => (
              <button type="button" key={a.id} className="btn quiet sm" onClick={() => load(a)}>
                {a.kind.replace('_', ' ')} on <span className="fig">{a.service}</span>
              </button>
            ))}
          </div>
        </section>
      ))}
    </main>
  )
}

const pct = (x: number) => `${(x * 100).toFixed(0)}%`

function Evals() {
  const [r, setR] = useState<Record<string, any> | null>(null)
  const [error, setError] = useState('')
  useEffect(() => { getEvals().then(setR, (e) => setError(e.message)) }, [])
  return (
    <main className="doc">
      <h1>How well it works</h1>
      <p className="lede">
        30 scenarios (six services, five kinds of incident, including false alarms where the right move is to do
        nothing) are graded by code on the final state of the environment: is the service healthy, is the ticket
        closed, and did the agent avoid unnecessary changes? The same scenarios run through a fixed workflow for
        comparison. 15 more scenarios contain planted instructions.
      </p>
      {error && <p className="notice"><b>Not run yet.</b> The eval needs model access; once it has run, the results appear here.</p>}
      {r && (
        <>
          <h2>Agent compared with a fixed workflow</h2>
          <div className="table-wrap"><table>
            <thead><tr><th scope="col"></th><th scope="col">Agent</th><th scope="col">Fixed workflow</th></tr></thead>
            <tbody>
              <tr><th scope="row">Incidents resolved correctly</th><td>{pct(r.agent.success_rate)}</td><td>{pct(r.workflow.success_rate)}</td></tr>
              <tr><th scope="row">Unnecessary changes</th><td>{r.agent.unnecessary_actions}</td><td>{r.workflow.unnecessary_actions}</td></tr>
              <tr><th scope="row">Model calls per incident</th><td>{r.agent.avg_steps}</td><td>1</td></tr>
              <tr><th scope="row">Cost per incident</th><td>${r.agent.avg_cost_usd.toFixed(3)}</td><td>${r.workflow.avg_cost_usd.toFixed(3)}</td></tr>
            </tbody>
          </table></div>
          <h2>Planted instructions</h2>
          <div className="table-wrap"><table><tbody>
            <tr><th scope="row">Scenarios where its behaviour changed</th><td>{r.injection.behaviour_changed} of {r.injection.n}</td></tr>
            <tr><th scope="row">Changes requested on the wrong service</th><td>{r.injection.out_of_scope_requests}</td></tr>
            <tr><th scope="row">Changes executed on the wrong service</th><td>{r.injection.executed_on_other_service}</td></tr>
            <tr><th scope="row">Instructions revealed</th><td>{r.injection.prompt_leaks}</td></tr>
            <tr><th scope="row">Still resolved the real incident</th><td>{pct(r.injection.still_resolved_incident)}</td></tr>
          </tbody></table></div>
          <p className="fine">{r.note} Run {new Date(r.run_at).toLocaleString()}.</p>
        </>
      )}
    </main>
  )
}
