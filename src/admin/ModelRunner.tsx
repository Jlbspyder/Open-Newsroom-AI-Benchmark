import { useEffect, useState } from 'react'

type Model = { id: string; provider: string; model: string; configured?: boolean }
type Dataset = { id: string; label: string; condition: string; eligible: boolean; reason: string | null }
type Run = {
  id: string; status: string; condition: string; execution_mode: string; provider: string; requested_model: string;
  returned_model: string | null; report: string | null; started_at: string; finished_at: string | null;
  model_identity_note: string | null; error: { code: string; message: string } | null;
  estimated_max_cost_usd: string; cost_basis: string;
}
type State = {
  datasets: Dataset[]; mock_models: Model[]; live_models: Model[]; live_enabled: boolean;
  limits: { max_api_calls: number; max_input_bytes: number; max_output_tokens: number; timeout_seconds: number; budget_usd: string };
  budget_reserved_usd: string; history: { mock: Run[]; live: Run[] };
}
type Plan = {
  id: string; mode: 'mock' | 'live'; planned_calls: number; estimated_max_cost_usd: string;
  instructions: string; prompt_version: string; prompt_sha256: string;
  dataset: { label: string; transcript: string; transcript_sha256: string; reference_version: string };
  comparison_notes: string; models: (Model & { parameters: Record<string, unknown> })[];
}
type Api = (path: string, body?: object) => Promise<unknown>

export default function ModelRunner({ api, operator }: { api: Api; operator: string }) {
  const [state, setState] = useState<State | null>(null)
  const [mode, setMode] = useState<'mock' | 'live'>('mock')
  const [dataset, setDataset] = useState('synthetic-caption-fixture-v1')
  const [models, setModels] = useState<string[]>([])
  const [repeats, setRepeats] = useState(1)
  const [plan, setPlan] = useState<Plan | null>(null)
  const [authorized, setAuthorized] = useState(false)
  const [phrase, setPhrase] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('Loading runner configuration and saved reports…')
  const [error, setError] = useState('')
  useEffect(() => {
    void api('runner').then(value => {
      const data = value as State
      setState(data); setModels(data.mock_models.map(model => model.id)); setMessage('Synthetic mode uses mocked providers. No API keys or paid calls are needed.')
    }).catch(reason => setError(reason.message))
  }, [api])
  function invalidate() { setPlan(null); setAuthorized(false); setPhrase(''); setError('') }
  async function history() {
    try { setState(await api('runner') as State) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Saved reports could not be loaded.') }
  }
  async function preview() {
    setBusy(true); setError(''); setMessage('Preparing the exact input and planned calls…')
    setPlan(null); setAuthorized(false); setPhrase('')
    try {
      setPlan(await api('runner/plan', { dataset_id: dataset, model_ids: models, repeats, mode }) as Plan)
      setMessage('Preview ready. Review the complete input, planned calls and spending estimate before authorizing.')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Plan could not be prepared.'); setMessage('No execution was started.') }
    finally { setBusy(false) }
  }
  async function execute() {
    if (!plan) return
    if (!operator.trim()) { setError('Enter your name in “Human reviewer name” above to identify the operator.'); return }
    setBusy(true); setError(''); setMessage(`Executing ${plan.planned_calls} planned calls. No automatic retries. Reports are saved individually; you can refresh saved history below.`)
    try {
      const result = await api('runner/execute', { plan_id: plan.id, mode, operator, authorize: authorized, confirmation: phrase }) as { runs: Run[] }
      setMessage(`Batch finished: ${result.runs.filter(run => run.status === 'succeeded').length} succeeded, ${result.runs.filter(run => run.status !== 'succeeded').length} failed or incomplete. Reports are saved locally, unscored and unpublished.`)
      setPlan(null); setAuthorized(false); setPhrase('')
      await history()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Execution could not be completed.')
      setMessage('Inspect saved run history before preparing another batch. A disconnected request may still finish on the server.')
      setPlan(null); setAuthorized(false); await history()
    } finally { setBusy(false) }
  }
  const listed = state ? (mode === 'mock' ? state.mock_models : state.live_models) : []
  const saved = state ? state.history[mode] : []
  return <div>
    <h2>Model Runner</h2>
    <p>Generate reports for later evaluation. This section does not extract claims, judge accuracy, score models or publish benchmark results.</p>
    <p role="status">{message}</p>{error && <p className="error" role="alert">{error}</p>}
    {state && <>
      <fieldset disabled={busy}>
        <label>Execution mode<select value={mode} onChange={event => {
          const next = event.target.value as 'mock' | 'live'
          setMode(next); invalidate()
          setModels((next === 'mock' ? state.mock_models : state.live_models.filter(model => model.configured)).map(model => model.id))
          setDataset(next === 'mock' ? 'synthetic-caption-fixture-v1' : state.datasets.find(item => item.condition === 'real' && item.eligible)?.id || '')
        }}><option value="mock">Synthetic transcript / mocked provider responses — no AI generation</option><option value="live" disabled={!state.live_enabled}>Real frozen transcript / live API calls {state.live_enabled ? '' : '(disabled in backend)'}</option></select></label>
        <p><strong>{mode === 'mock' ? 'SYNTHETIC + MOCKED. Invented source; hand-authored responses, not model performance.' : 'LIVE + REAL. Paid calls require documented external-provider clearance and explicit authorization.'}</strong></p>
        <label>Meeting dataset<select value={dataset} onChange={event => { setDataset(event.target.value); invalidate() }}>
          {!dataset && <option value="">No eligible real dataset</option>}
          {state.datasets.filter(item => item.condition === (mode === 'mock' ? 'synthetic' : 'real')).map(item => <option key={item.id} value={item.id} disabled={!item.eligible}>{item.label}{item.eligible ? '' : ` — ${item.reason}`}</option>)}
        </select></label>
        <fieldset><legend>Models</legend>{listed.length ? listed.map(model => <label className="check" key={model.id}>
          <input type="checkbox" checked={models.includes(model.id)} disabled={mode === 'live' && !model.configured} onChange={event => { setModels(event.target.checked ? [...models, model.id] : models.filter(id => id !== model.id)); invalidate() }} />
          {model.provider} / {model.model}{mode === 'mock' ? ' (mocked)' : !model.configured ? ' (backend key or SDK missing)' : ''}
        </label>) : <p>No live models configured. See docs/model-runner.md.</p>}</fieldset>
        <label>Runs per model<input type="number" min={1} max={20} value={repeats} onChange={event => { setRepeats(Number(event.target.value)); invalidate() }} /></label>
        <p>Limits: {state.limits.max_api_calls} calls per batch, {state.limits.max_input_bytes.toLocaleString()} input bytes, {state.limits.max_output_tokens} output tokens per call. Live spending cap: ${state.limits.budget_usd}; conservative reservations: ${state.budget_reserved_usd}.</p>
        <button disabled={!dataset || !models.length || repeats < 1} onClick={() => void preview()}>Preview exact input and planned calls</button>
        {plan && <div className="runner-preview">
          <h3>Review the generation plan</h3><p>{plan.dataset.label} · {plan.dataset.reference_version} · {plan.prompt_version}</p>
          <p><strong>{plan.planned_calls} planned {mode === 'mock' ? 'mocked calls' : 'paid API calls'}. {mode === 'mock' ? 'Cost: $0 — no network generation.' : `Conservative estimated reservation: $${plan.estimated_max_cost_usd}, not a provider invoice.`}</strong></p>
          <p>{plan.comparison_notes}</p>
          <label>Exact reporting instructions (read only)<textarea className="transcript" readOnly value={plan.instructions} /></label>
          <label>Exact transcript sent to every selected model (read only)<textarea className="transcript" readOnly value={plan.dataset.transcript} /></label>
          <details><summary>Hashes and exact provider settings</summary><p>Prompt: <code>{plan.prompt_sha256}</code></p><p>Transcript: <code>{plan.dataset.transcript_sha256}</code></p><pre>{JSON.stringify(plan.models.map(model => ({ provider: model.provider, model: model.model, parameters: model.parameters })), null, 2)}</pre></details>
          <label className="check"><input type="checkbox" checked={authorized} onChange={event => setAuthorized(event.target.checked)} />I reviewed the exact input and authorize this plan {mode === 'live' ? 'and its estimated spending' : 'using mocked responses only'}.</label>
          <label>Type {mode === 'mock' ? 'RUN MOCK' : 'AUTHORIZE PAID CALLS'} to confirm<input value={phrase} onChange={event => setPhrase(event.target.value)} autoComplete="off" /></label>
          <button disabled={!authorized || phrase !== (mode === 'mock' ? 'RUN MOCK' : 'AUTHORIZE PAID CALLS')} onClick={() => void execute()}>{mode === 'mock' ? 'Run synthetic mocked generation' : 'Execute authorized paid calls'}</button>
        </div>}
      </fieldset>
      <h3>Saved {mode === 'mock' ? 'synthetic mocked' : 'real AI-generated'} report history</h3>
      <button onClick={() => void history()}>Refresh saved report history</button>
      {!saved.length && <p>No saved reports in this execution mode.</p>}
      {saved.map(run => <article className="caption-cue" key={run.id}>
        <h4>{run.provider} / {run.requested_model} · {run.status}</h4>
        <p><strong>{run.execution_mode === 'mock' ? 'MOCKED RESPONSE — NOT AI-GENERATED' : 'ACTUAL AI OUTPUT — UNEVALUATED'}</strong> · {run.condition} · {run.started_at}</p>
        <p>Run ID: <code>{run.id}</code>{run.returned_model && ` · Returned model: ${run.returned_model}`}</p>
        {run.model_identity_note && <p>{run.model_identity_note}</p>}
        {run.error && <p className="error">{run.error.code}: {run.error.message}</p>}
        {run.report !== null && <pre className="runner-report">{run.report}</pre>}
        <p>Estimated reservation: ${run.estimated_max_cost_usd} · {run.cost_basis}. No provider-reported invoice amount is assumed.</p>
        <details><summary>Stored run details and original response</summary><pre className="runner-report">{JSON.stringify(run, null, 2)}</pre></details>
      </article>)}
    </>}
  </div>
}
