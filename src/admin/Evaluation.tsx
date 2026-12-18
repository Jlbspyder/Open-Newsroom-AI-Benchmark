import { useEffect, useState } from 'react'

type Claim = { id: string; excerpt: string; start: number; end: number; statement: string; categories: string[]; entities: string[]; numbers: string[]; dates: string[]; quotations: string[] }
type Evidence = { excerpt: string; cue_id: string; timestamp: string }
type Assessment = { claim_id: string; outcome: string; reference_ids: string[]; evidence: Evidence[]; explanation: string; categories: string[]; investigation_required: boolean }
type Coverage = { fact_id: string; outcome: string; report_excerpt: string; explanation: string }
type Decisions = { claims: Claim[]; assessments: Assessment[]; coverage: Coverage[] }
type Source = { report: string; transcript: string; facts: { id: string; statement: string; completeness: boolean; input_supported: string }[]; cues: { id: string; timestamp: string; text: string }[] }
type RecordValue = { id: string; revision: number; condition: string; mode: string; revealed: boolean; source: Source; status: string; automated: Decisions | null; human: Decisions | null; final: Decisions | null; timing: { active_seconds: number; started_at: string | null }; evaluation_error?: string; checks: unknown[]; evaluator_runs: unknown[]; reliability?: unknown; category_reliability?: unknown; efficiency?: unknown; history: unknown[] }
type State = { reports: { id: string; label: string; condition: string }[]; models: { id: string; model: string }[]; evaluations: RecordValue[] }
type Plan = { id: string; mode: string; planned_calls: number; estimated_max_cost_usd: string; instructions: string; dataset: { transcript: string } }
const outcomes = { supported: 'Supported — the source confirms the claim', contradicted: 'Contradicted — the source directly conflicts', unsupported: 'Unsupported — cannot substantiate from this source', uncertain: 'Uncertain — evidence is ambiguous', not_assessable: 'Not assessable — outside the evaluation criteria' }
const categoryLabels = { quote: 'Accuracy of quotes', speaker: 'Accuracy of who said what', number: 'Accuracy of numbers and figures', decision: 'Accuracy of votes and decisions', unsupported: 'Claims supported by the source' }
const empty = (source: Source): Decisions => ({ claims: [], assessments: [], coverage: source.facts.filter(f => f.completeness && f.input_supported === 'yes').map(f => ({ fact_id: f.id, outcome: 'uncertain', report_excerpt: '', explanation: 'Awaiting human review.' })) })

export default function Evaluation({ api, reviewer }: { api: (path: string, body?: object) => Promise<unknown>; reviewer: string }) {
  const [state, setState] = useState<State | null>(null)
  const [current, setCurrent] = useState<RecordValue | null>(null)
  const [draft, setDraft] = useState<Decisions | null>(null)
  const [report, setReport] = useState('synthetic-eval-accurate')
  const [mode, setMode] = useState('assisted')
  const [model, setModel] = useState('mock-openai')
  const [notes, setNotes] = useState('')
  const [plan, setPlan] = useState<Plan | null>(null)
  const [phrase, setPhrase] = useState('')
  const [authorized, setAuthorized] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [dirty, setDirty] = useState(false)
  useEffect(() => { let active = true; api('evaluation').then(value => { if (active) setState(value as State) }).catch(error => { if (active) setError(String(error.message)) }); return () => { active = false } }, [api])
  function select(record: RecordValue) {
    if (dirty && !window.confirm('Discard unsaved evaluation changes?')) return
    setCurrent(record); setDraft(structuredClone(record.human || empty(record.source))); setDirty(false); setPlan(null); setError(''); setNotes(''); setModel(record.condition === 'synthetic' ? 'mock-openai' : '')
  }
  async function run(operation: () => Promise<void>) {
    setBusy(true); setMessage(''); setError('')
    try { await operation() } catch (error) { setError(error instanceof Error ? error.message : 'Evaluation request failed. Your edits remain on this page.') }
    finally { setBusy(false) }
  }
  function update(value: Decisions) { setDraft(value); setDirty(true); setMessage('') }
  async function save(action = 'save') {
    if (!current || !draft) return
    if (!reviewer.trim()) throw new Error('Enter your human reviewer name above before saving.')
    const record = await api('evaluation/review', { id: current.id, expected_revision: current.revision, reviewer, action, decisions: action === 'save' || action === 'approve' ? draft : null, notes }) as RecordValue
    setCurrent(record); setDirty(false); setState(await api('evaluation') as State); setMessage('Evaluation saved to local storage. You can refresh and resume.')
  }
  function addClaim() {
    if (!draft) return
    const id = `human-${crypto.randomUUID()}`
    update({ ...draft, claims: [...draft.claims, { id, excerpt: '', start: 0, end: 1, statement: '', categories: ['unsupported'], entities: [], numbers: [], dates: [], quotations: [] }], assessments: [...draft.assessments, { claim_id: id, outcome: 'uncertain', reference_ids: [], evidence: [], explanation: 'Awaiting human review.', categories: ['unsupported'], investigation_required: true }] })
  }
  return <section className="evaluation"><h2>Evaluation</h2>
    <p><strong>Local, provisional judgments. No public benchmark scores.</strong> Synthetic reports and mocked evaluator responses demonstrate the workflow only; they do not establish evaluator reliability.</p>
    <p role="status">{message}</p>{error && <p role="alert" className="error">{error}</p>}
    <fieldset disabled={busy}>
      <label>Saved report<select value={report} onChange={e => setReport(e.target.value)}>{state?.reports.map(r => <option key={r.id} value={r.id}>{r.condition}: {r.label}</option>)}</select></label>
      <label>Review workflow<select value={mode} onChange={e => setMode(e.target.value)}><option value="assisted">AI-assisted review</option><option value="manual">Independent manual review — suggestions hidden</option></select></label>
      <button onClick={() => void run(async () => {
        if (dirty) throw new Error('Save your current changes before starting another evaluation.')
        if (!reviewer.trim()) throw new Error('Enter your human reviewer name above.')
        select(await api('evaluation/start', { report_id: report, mode, reviewer }) as RecordValue)
        setState(await api('evaluation') as State)
      })}>Start a separate evaluation</button>
      <label>Resume saved evaluation<select value={current?.id || ''} onChange={e => { const r = state?.evaluations.find(r => r.id === e.target.value); if (r) select(r) }}><option value="">Choose a saved evaluation</option>{state?.evaluations.map(r => <option key={r.id} value={r.id}>{r.condition} · {r.mode} · {r.status} · {r.id}</option>)}</select></label>
      {current && draft && <>
        <p><strong>{current.condition === 'synthetic' ? 'SYNTHETIC — invented reports and mocked judgments' : 'REAL — private provisional evaluation'}</strong> · {current.mode} · {current.status} · revision {current.revision}{dirty && ' · Unsaved changes'}</p>
        <h3>Original report</h3><p className="evaluation-report">{current.source.report}</p>
        <details><summary>Exact model input and associated reference facts</summary><pre className="evaluation-source">{current.source.transcript}</pre><ul>{current.source.facts.map(f => <li key={f.id}>{f.id}: {f.statement}</li>)}</ul></details>
        <h3>Review time</h3><p>{Math.round(current.timing.active_seconds)} saved active seconds. {current.timing.started_at ? 'Timer running — pause before leaving the page.' : 'Timer paused.'} Source preparation time is separate.</p>
        <button disabled={dirty || !!current.timing.started_at} onClick={() => void run(() => save('start_timer'))}>Start or resume timing</button><button disabled={dirty || !current.timing.started_at} onClick={() => void run(() => save('pause_timer'))}>Pause timing</button>
        {current.mode === 'manual' && !current.revealed ? <><p>Independent mode: no extracted claims or automated judgments are shown. Add your own claims and evidence, save and approve before revealing suggestions.</p><button disabled={dirty || !current.final} onClick={() => void run(() => save('reveal'))}>Lock independent judgments and reveal automation</button></> : <>
          <label>Evaluator model — independent of the report writer<select value={model} onChange={e => { setModel(e.target.value); setPlan(null) }}>{current.condition === 'synthetic' ? <option value="mock-openai">Mock evaluator — no API calls</option> : <><option value="">Choose a configured evaluator</option>{state?.models.map(m => <option key={m.id} value={m.id}>{m.id}: {m.model}</option>)}</>}</select></label>
          <button disabled={!!current.automated || current.evaluator_runs.length > 0 || dirty} onClick={() => void run(async () => { setPlan(await api('evaluation/plan', { id: current.id, model_id: model }) as Plan); setAuthorized(false); setPhrase('') })}>Preview evaluation input and cost</button>
          {plan && <><p>{plan.planned_calls} planned {plan.mode === 'mock' ? 'mocked' : 'paid'} call; estimated reservation ${plan.estimated_max_cost_usd}. Generation and evaluation share the live spending ledger.</p><details><summary>Exact evaluator instructions and input</summary><pre className="evaluation-source">{plan.instructions}{'\n'}{plan.dataset.transcript}</pre></details>
            <label className="check"><input type="checkbox" checked={authorized} onChange={e => setAuthorized(e.target.checked)} />I reviewed the input, limits and cost and authorize this evaluation.</label><label>Confirmation phrase<input value={phrase} onChange={e => setPhrase(e.target.value)} placeholder={plan.mode === 'mock' ? 'RUN MOCK' : 'AUTHORIZE PAID CALLS'} /></label>
            <button disabled={!authorized || !reviewer.trim()} onClick={() => void run(async () => { const r = await api('evaluation/execute', { plan_id: plan.id, mode: plan.mode, operator: reviewer, authorize: authorized, confirmation: phrase }) as RecordValue; setCurrent(r); setPlan(null); setState(await api('evaluation') as State); setMessage(r.evaluation_error || 'Proposed evaluation saved. Human review is required.') })}>Execute evaluation</button>
          </>}
        </>}
        {current.evaluation_error && <p role="alert" className="error">{current.evaluation_error}</p>}
        {current.automated && <details><summary>Original automated suggestions — preserved unchanged</summary><pre className="evaluation-source">{JSON.stringify(current.automated, null, 2)}</pre></details>}
        {current.automated && <button disabled={dirty} onClick={() => update(structuredClone(current.automated!))}>Copy suggestions into human review draft</button>}
        <h3>Human claim review</h3><p>Supported confirms a claim; contradicted directly conflicts; unsupported cannot be substantiated and does not mean fabricated. Uncertain and not assessable stay separate.</p>
        {draft.claims.map((claim, index) => {
          const assessment = draft.assessments.find(a => a.claim_id === claim.id)!
          const edit = (c: Partial<Claim>, a: Partial<Assessment> = {}) => update({ ...draft, claims: draft.claims.map((v, i) => i === index ? { ...v, ...c } : v), assessments: draft.assessments.map(v => v.claim_id === claim.id ? { ...v, ...a, categories: c.categories || v.categories } : v) })
          return <fieldset key={claim.id}><legend>Claim {index + 1} · {claim.id}</legend>
            <label>Exact report excerpt<textarea value={claim.excerpt} onChange={e => { const excerpt = e.target.value; const start = Array.from(current.source.report.slice(0, current.source.report.indexOf(excerpt))).length; edit({ excerpt, start, end: start + Array.from(excerpt).length }) }} /></label>
            <label>Start position (Unicode characters)<input type="number" value={claim.start} onChange={e => edit({ start: Number(e.target.value) })} /></label><label>End position<input type="number" value={claim.end} onChange={e => edit({ end: Number(e.target.value) })} /></label>
            <label>Factual statement<textarea value={claim.statement} onChange={e => edit({ statement: e.target.value })} /></label>
            <div>{Object.entries(categoryLabels).map(([id, label]) => <label className="check" key={id}><input type="checkbox" checked={claim.categories.includes(id)} onChange={e => edit({ categories: e.target.checked ? [...claim.categories, id] : claim.categories.filter(c => c !== id) })} />{label}</label>)}</div>
            {(['entities', 'numbers', 'dates', 'quotations'] as const).map(field => <label key={field}>{field} — one per line<textarea value={claim[field].join('\n')} onChange={e => edit({ [field]: e.target.value.split('\n').filter(Boolean) })} /></label>)}
            <label>Human assessment<select value={assessment.outcome} onChange={e => edit({}, { outcome: e.target.value })}>{Object.entries(outcomes).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
            <label>Use exact timestamped source evidence<select value="" onChange={e => { const cue = current.source.cues.find(c => c.id === e.target.value); if (cue) edit({}, { evidence: [...assessment.evidence.filter(v => v.cue_id !== cue.id), { excerpt: cue.text, cue_id: cue.id, timestamp: cue.timestamp }] }) }}><option value="">Choose a cue to attach</option>{current.source.cues.map(c => <option key={c.id} value={c.id}>{c.timestamp} · {c.text}</option>)}</select></label>
            {assessment.evidence.map((e, i) => <div key={i}><p><strong>{e.timestamp} · {e.cue_id}</strong> {e.excerpt}</p><button onClick={() => edit({}, { evidence: assessment.evidence.filter((_, j) => j !== i) })}>Remove evidence {i + 1}</button></div>)}
            <label>Related reference fact IDs — comma separated<input value={assessment.reference_ids.join(',')} onChange={e => edit({}, { reference_ids: e.target.value.split(',').map(v => v.trim()).filter(Boolean) })} /></label>
            <label>Reason for assessment<textarea value={assessment.explanation} onChange={e => edit({}, { explanation: e.target.value })} /></label><label className="check"><input type="checkbox" checked={assessment.investigation_required} onChange={e => edit({}, { investigation_required: e.target.checked })} />Further investigation required</label>
            <button onClick={() => { update({ ...draft, claims: draft.claims.filter(c => c.id !== claim.id), assessments: draft.assessments.filter(a => a.claim_id !== claim.id) }) }}>Remove invalid or combined claim</button>
          </fieldset>
        })}
        <button onClick={addClaim}>Add a missed claim or split-off claim</button>
        <h3>Important facts captured</h3><p>Omissions are separate from factual errors in claims the report made. Only important facts available in the original input are checked.</p>
        {draft.coverage.map((coverage, index) => { const edit = (change: Partial<Coverage>) => update({ ...draft, coverage: draft.coverage.map((v, i) => i === index ? { ...v, ...change } : v) }); return <fieldset key={coverage.fact_id}><legend>{coverage.fact_id}: {current.source.facts.find(f => f.id === coverage.fact_id)?.statement}</legend><label>Coverage decision<select value={coverage.outcome} onChange={e => edit({ outcome: e.target.value })}>{['accurate', 'partial', 'inaccurate', 'omitted', 'uncertain'].map(v => <option key={v} value={v}>{v}</option>)}</select></label><label>Exact report evidence<textarea value={coverage.report_excerpt} onChange={e => edit({ report_excerpt: e.target.value })} /></label><label>Coverage explanation<textarea value={coverage.explanation} onChange={e => edit({ explanation: e.target.value })} /></label></fieldset> })}
        <label>Reviewer notes — explain substantive changes<textarea value={notes} onChange={e => setNotes(e.target.value)} /></label>
        <button onClick={() => void run(() => save())}>Save evaluation progress</button><button onClick={() => void run(() => save('approve'))}>Approve local human assessment</button>
        <details><summary>Deterministic checks, timing, cost and revision history</summary><pre className="evaluation-source">{JSON.stringify({ checks: current.checks, timing: current.timing, efficiency: current.efficiency, evaluator_runs: current.evaluator_runs, history: current.history }, null, 2)}</pre></details>
        {current.reliability !== undefined && <details><summary>Independent agreement comparison — sample sizes and exclusions</summary><p>Mocked results test calculations only. These are not measured LLM reliability.</p><pre className="evaluation-source">{JSON.stringify({ overall: current.reliability, categories: current.category_reliability }, null, 2)}</pre></details>}
        {current.final && <p>Final local human assessment saved. Phase 4C scoring and publication have not run.</p>}
      </>}
    </fieldset>
  </section>
}
