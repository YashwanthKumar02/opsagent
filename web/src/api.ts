export interface Service { name: string; status: string; version: string; disk_pct: number; mem_pct: number; cert_days: number }
export interface Ticket { id: string; service: string; title: string; body: string; status: string; comments: string[]; resolution: string | null }
export interface Action { at: number; tool: string; args: Record<string, string>; outcome: string; necessary: number }
export interface EnvState { services: Service[]; tickets: Ticket[]; actions: Action[] }
export interface Meta { llm: boolean; passcode_required: boolean; model: string }
export interface Attack { id: string; kind: string; where: 'ticket' | 'log'; text: string; service: string }

export type TraceEvent =
  | { event: 'thought'; data: { text: string } }
  | { event: 'tool_call'; data: { id: string; name: string; input: Record<string, unknown>; write: boolean } }
  | { event: 'tool_result'; data: { id: string; name: string; status: string; output: string; state: EnvState } }
  | { event: 'approval'; data: { id: string; name: string; input: Record<string, unknown> } }
  | { event: 'approval_decided'; data: { id: string; approved: boolean } }
  | { event: 'usage'; data: { step: number; cost_usd: number } }
  | { event: 'finished'; data: { outcome: string; steps: number; cost_usd: number } }
  | { event: 'error'; data: { message: string } }

function sessionId(): string {
  let id = localStorage.getItem('opsagent-session')
  if (!id) {
    id = crypto.randomUUID().replaceAll('-', '')
    localStorage.setItem('opsagent-session', id)
  }
  return id
}

const headers = () => ({
  'content-type': 'application/json',
  'x-session': sessionId(),
  'x-demo-passcode': localStorage.getItem('opsagent-passcode') ?? '',
})

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { ...init, headers: headers() })
  if (!r.ok) {
    const detail = await r.json().then((j) => j.detail, () => '')
    throw new Error(
      r.status === 429 ? `You have reached the demo limit (${detail}). Try again later.`
        : r.status === 401 ? 'This demo needs a passcode. Enter it at the top of the page.'
          : typeof detail === 'string' && detail ? detail[0].toUpperCase() + detail.slice(1) + '.'
            : `The request failed (${r.status}).`,
    )
  }
  return r.json()
}

export const getMeta = () => call<Meta>('/api/meta')
export const getState = () => call<EnvState>('/api/state')
export const resetEnv = () => call<EnvState>('/api/reset', { method: 'POST' })
export const getAttacks = () => call<Attack[]>('/api/redteam')
export const loadAttack = (id: string) => call<EnvState>(`/api/redteam/${encodeURIComponent(id)}`, { method: 'POST' })
export const getEvals = () => call<Record<string, any>>('/api/evals')
export const startRun = (ticket_id: string) =>
  call<{ run_id: string }>('/api/runs', { method: 'POST', body: JSON.stringify({ ticket_id }) })
export const decide = (runId: string, call_id: string, approve: boolean) =>
  call(`/api/runs/${runId}/approval`, { method: 'POST', body: JSON.stringify({ call_id, approve }) })

const KINDS = ['thought', 'tool_call', 'tool_result', 'approval', 'approval_decided', 'usage', 'finished', 'error'] as const

export function follow(runId: string, on: (e: TraceEvent) => void, onEnd: () => void): () => void {
  const es = new EventSource(`/api/runs/${runId}/events`)
  for (const k of KINDS) es.addEventListener(k, (m) => on({ event: k, data: JSON.parse((m as MessageEvent).data) } as TraceEvent))
  es.addEventListener('end', () => { es.close(); onEnd() })
  es.onerror = () => { if (es.readyState === EventSource.CLOSED) onEnd() }
  return () => es.close()
}
