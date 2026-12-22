// Shared pieces of the "sea chart" system. Keep identical in DocGround and OpsAgent.

/** Chart position-fix symbol, used as the brand mark. */
export function Mark({ shape = 'circle' }: { shape?: 'circle' | 'triangle' }) {
  return (
    <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
      {shape === 'circle'
        ? <circle cx="11" cy="11" r="8" fill="none" stroke="#9cc6d9" strokeWidth="1.75" />
        : <path d="M11 3.5 19 17.5H3z" fill="none" stroke="#9cc6d9" strokeWidth="1.75" strokeLinejoin="round" />}
      <circle cx="11" cy={shape === 'circle' ? 11 : 12.5} r="2.25" fill="#f7f5ee" />
    </svg>
  )
}

/** Four depth bands; `value` is 0..1. */
export function Depth({ value, label, figure }: { value: number; label: string; figure: string }) {
  const n = Math.max(1, Math.min(4, Math.ceil(value * 4)))
  return (
    <div className="depth" title={`${label} ${figure}`}>
      <span className="depth-bands" data-n={n} aria-hidden="true"><i /><i /><i /><i /></span>
      <span className="depth-label">{label} <span className="fig">{figure}</span></span>
    </div>
  )
}
