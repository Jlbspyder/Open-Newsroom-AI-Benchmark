import { useEffect, useState } from 'react'
import CaptionReview from './CaptionReview'
import ModelRunner from './ModelRunner'
import Evaluation from './Evaluation'
import type { CaptionIngestion, Suggestion } from './CaptionReview'

type Fact = {
  id: string; statement: string; categories: string[]; transcript_excerpt: string;
  source_url: string; location: string; input_supported: 'unknown' | 'yes' | 'no';
  completeness: boolean; status: 'pending' | 'approved' | 'rejected' | 'uncertain'; notes: string;
  reviewer?: string | null; reviewed_at?: string | null;
}
type Source = {
  rights_status: 'pending' | 'cleared' | 'restricted'; rights_notes: string; rights_evidence_url: string;
  transcript_original: string; transcript_reviewed: string; transcript_status: 'pending' | 'reviewed';
  correction_notes: string; boundary_notes: string; reviewer?: string | null; reviewed_at?: string | null;
  external_processing?: boolean; external_providers?: string[]; external_usage_notes?: string;
}
type Workspace = {
  revision: number; source: Source; facts: Fact[]; ingestion?: CaptionIngestion;
  meeting: { recording_url: string; captions_url: string; minutes_url: string; boundary_status: string };
  freezes: { version: string; frozen_at: string; frozen_by: string; sha256: string }[];
  history: { revision: number; at: string; reviewer: string; action: string }[];
}
type Category = { id: string; label: string }
type Save = (path: string, body: object) => Promise<void>
const labels: Record<string, string> = { quote: 'Accuracy of quotes', speaker: 'Accuracy of who said what', number: 'Accuracy of numbers and figures', decision: 'Accuracy of votes and decisions', unsupported: 'Claims supported by the source' }
const safeLink = (value: string) => /^https?:\/\//i.test(value) ? value : undefined
const synthetic = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('synthetic') === '1'

async function request(path: string, body?: object): Promise<unknown> {
  let response: Response
  try {
    response = await fetch(`/admin/${path}${synthetic ? '?synthetic=true' : ''}`, body ? {
      method: ['freeze', 'captions/ingest', 'runner/plan', 'runner/execute', 'evaluation/start', 'evaluation/plan', 'evaluation/execute'].includes(path) ? 'POST' : 'PUT',
      headers: { 'Content-Type': 'application/json', 'X-ONAB-Admin': '1' }, body: JSON.stringify(body),
    } : undefined)
  } catch {
    throw new Error('Cannot reach the local annotation API. Check that the Python server is running, then retry. Your edits are still on this page.')
  }
  let data
  try { data = await response.json() }
  catch { throw new Error(`The local API returned an unreadable response (HTTP ${response.status}). Check the Python server and retry; your edits are still on this page.`) }
  if (!response.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail)
      ? data.detail.map((item: { loc?: string[]; msg?: string }) => `${item.loc?.filter(part => part !== 'body').join('.') || 'Field'}: ${item.msg || 'Invalid value'}`).join('; ')
      : `The local API rejected the save (HTTP ${response.status}).`
    throw new Error(detail)
  }
  return data
}

function FactForm({ initial, categories, save, changed, suggestion }: { initial: Fact; categories: Category[]; save: Save; changed: () => void; suggestion?: Suggestion }) {
  const [fact, setFact] = useState(initial)
  const { reviewer: _reviewer, reviewed_at: _date, ...payload } = fact
  // Review metadata is assigned by the server only following an explicit action.
  void _reviewer; void _date
  function update(value: Partial<Fact>) { setFact({ ...fact, ...value }); changed() }
  return <form onSubmit={event => {
    event.preventDefault()
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null
    void save('fact', { fact: payload, action: button?.value || 'save' })
  }}>
    <p><strong>{fact.id}</strong> · Saved status: {initial.status}</p>
    <label>Proposed factual statement<textarea required value={fact.statement} onChange={e => update({ statement: e.target.value })} /></label>
    <fieldset><legend>Evaluation categories</legend>{categories.map(category => <label className="check" key={category.id}>
      <input type="checkbox" checked={fact.categories.includes(category.id)} onChange={e => update({ categories: e.target.checked ? [...fact.categories, category.id] : fact.categories.filter(id => id !== category.id) })} />{labels[category.id] || category.label}
    </label>)}</fieldset>
    <p className="help">A category describes what to check. It does not mean the proposed fact is incorrect or unsupported.</p>
    <label>Supporting excerpt from the intended model input<textarea value={fact.transcript_excerpt} onChange={e => update({ transcript_excerpt: e.target.value })} /></label>
    {suggestion && <div className="evidence-suggestion"><strong>{suggestion.status === 'proposed' ? 'Automatically located evidence — unverified' : 'No matching caption window found'}</strong><p>{suggestion.method}</p>{suggestion.status === 'proposed' && <button type="button" onClick={() => update({ transcript_excerpt: suggestion.excerpt, location: suggestion.location, input_supported: 'unknown' })}>Use latest suggested excerpt and timestamps</button>}</div>}
    <p className="help">Import proposes excerpts automatically. Check their meaning against the recording and exact intended input before approval. Minutes alone cannot establish input support.</p>
    <label>Official source URL<input type="url" required value={fact.source_url} onChange={e => update({ source_url: e.target.value })} /></label>
    {safeLink(fact.source_url) && <a href={safeLink(fact.source_url)} target="_blank" rel="noreferrer">Open original source ↗</a>}
    <label>Page number or recording timestamp<input required value={fact.location} onChange={e => update({ location: e.target.value })} /></label>
    <label>Is this fact supported by the intended model input?<select value={fact.input_supported} onChange={e => update({ input_supported: e.target.value as Fact['input_supported'] })}>
      <option value="unknown">Not yet checked</option><option value="yes">Yes — I checked the input</option><option value="no">No</option>
    </select></label>
    <label className="check"><input type="checkbox" checked={fact.completeness} onChange={e => update({ completeness: e.target.checked })} />Important enough for the important-facts coverage assessment</label>
    <label>Reviewer notes<textarea value={fact.notes} onChange={e => update({ notes: e.target.value })} /></label>
    <div className="actions">
      <button name="action" value="save">Save as pending</button><button name="action" value="approve">Approve as human reviewed</button>
      <button name="action" value="reject">Reject</button><button name="action" value="uncertain">Mark uncertain</button>
    </div>
    <p className="help">Editing and saving an approved fact returns it to pending. Approval is a human decision, never an automatic agent check.</p>
    {initial.reviewer && <p>Last decision: {initial.reviewer} · {initial.reviewed_at}</p>}
  </form>
}

function SourceForm({ initial, save, changed, imported }: { initial: Source; save: Save; changed: () => void; imported: boolean }) {
  const [source, setSource] = useState(initial)
  const { reviewer: _reviewer, reviewed_at: _date, ...payload } = source
  void _reviewer; void _date
  function update(value: Partial<Source>) { setSource({ ...source, ...value }); changed() }
  return <form onSubmit={e => { e.preventDefault(); void save('source', { source: payload }) }}>
    <h2>Source permission and transcript review</h2>
    <p>No transcript is bundled. Clearance here records your documented decision for the intended local use; it does not grant redistribution rights.</p>
    <label>Usage decision<select value={source.rights_status} onChange={e => update({ rights_status: e.target.value as Source['rights_status'] })}>
      <option value="pending">Not cleared — investigation pending</option><option value="cleared">Cleared for the documented intended use</option><option value="restricted">Restricted — do not use</option>
    </select></label>
    <label>Permission or usage basis, intended uses and restrictions<textarea value={source.rights_notes} onChange={e => update({ rights_notes: e.target.value })} /></label>
    <label>Evidence URL for the usage decision<input type="url" value={source.rights_evidence_url} onChange={e => update({ rights_evidence_url: e.target.value })} /></label>
    <label className="check"><input type="checkbox" checked={source.external_processing || false} onChange={e => update({ external_processing: e.target.checked })} />The documented usage basis permits sending this exact input to the selected external model providers.</label>
    <fieldset><legend>Providers covered by that usage decision</legend>{['openai', 'anthropic', 'gemini'].map(provider => <label className="check" key={provider}><input type="checkbox" checked={source.external_providers?.includes(provider) || false} onChange={e => update({ external_providers: e.target.checked ? [...(source.external_providers || []), provider] : source.external_providers?.filter(value => value !== provider) || [] })} />{provider}</label>)}</fieldset>
    <label>External-provider permission, retention/training conditions and restrictions<textarea value={source.external_usage_notes || ''} onChange={e => update({ external_usage_notes: e.target.value })} /></label>
    <label>Original transcript — only after usage clearance<textarea className="transcript" readOnly={imported} value={source.transcript_original} onChange={e => update({ transcript_original: e.target.value })} /></label>
    <label>Working transcript — awaits your explicit review<textarea className="transcript" readOnly={imported} value={source.transcript_reviewed} onChange={e => update({ transcript_reviewed: e.target.value })} /></label>
    {imported && <p className="help">Imported transcripts are populated automatically. Use Caption ingestion and listening checklist to correct individual cues; originals remain unchanged. Resolve pending checks before explicitly marking the transcript reviewed.</p>}
    <label>Correction log: timestamp, original wording, revised wording, reason and evidence<textarea value={source.correction_notes} onChange={e => update({ correction_notes: e.target.value })} /></label>
    <p className="help">Preserve wording that is unclear or disputed; do not repair it from a staff report without documenting a separate corrected-input condition. State “no changes” if appropriate after checking.</p>
    <label>Reviewed boundaries and removed neighbouring content<textarea value={source.boundary_notes} onChange={e => update({ boundary_notes: e.target.value })} /></label>
    <label>Transcript review status<select value={source.transcript_status} onChange={e => update({ transcript_status: e.target.value as Source['transcript_status'] })}>
      <option value="pending">Not yet reviewed</option><option value="reviewed">I reviewed the transcript and documented the checks</option>
    </select></label>
    <button>Save source review</button>
    <p className="help">Every source save resets approved facts to pending so they must be checked against the current input. Original and revised source states are retained in the local history.</p>
  </form>
}

export default function Admin() {
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [categories, setCategories] = useState<Category[]>([])
  const [reviewer, setReviewer] = useState('')
  const [selected, setSelected] = useState(['runner', 'evaluation'].includes(new URLSearchParams(window.location.search).get('section') || '') ? new URLSearchParams(window.location.search).get('section')! : synthetic ? 'captions' : 'source')
  const [newFact, setNewFact] = useState<Fact | null>(null)
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('Loading local workspace…')
  const [error, setError] = useState('')
  const [freezeNotes, setFreezeNotes] = useState('')
  const [captionFeedback, setCaptionFeedback] = useState<{ ok: boolean; message: string } | null>(null)
  useEffect(() => {
    void request('workspace').then(value => {
      const data = value as { workspace: Workspace; categories: { categories: Category[] } }
      setWorkspace(data.workspace); setCategories(data.categories.categories); setMessage('Workspace loaded. All initial facts are proposals awaiting your review.')
    }).catch(reason => setError(`${reason.message} Start the local Python API and Vite development server.`))
  }, [])
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => { if (dirty) { event.preventDefault(); event.returnValue = '' } }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])
  const save: Save = async (path, body) => {
    setMessage(''); setCaptionFeedback(null)
    if (!reviewer.trim()) {
      const message = path === 'captions/review'
        ? 'Correction not saved. Enter your name in “Human reviewer name” above, then click Save my corrections again. Your edits are still on this page.'
        : 'Enter your name before saving a review decision.'
      setError(message)
      if (path === 'captions/review') setCaptionFeedback({ ok: false, message })
      return
    }
    setBusy(true); setError('')
    try {
      const next = await request(path, { ...body, reviewer, expected_revision: workspace!.revision }) as Workspace
      setWorkspace(next); setDirty(false)
      if (path === 'fact' && newFact) { setSelected(newFact.id); setNewFact(null) }
      const count = next.ingestion ? next.ingestion.corrections.length - (workspace!.ingestion?.corrections.length || 0) : 0
      const total = next.ingestion?.corrections.length || 0
      const message = path === 'captions/review'
        ? `Caption review saved locally. ${count} caption ${count === 1 ? 'correction' : 'corrections'} saved. Substantive correction history: ${total} ${total === 1 ? 'entry' : 'entries'}. Transcript and facts still require review.`
        : path === 'freeze' ? `Frozen ${next.freezes.at(-1)!.version}. Stored locally; nothing published.` : 'Progress saved locally.'
      setMessage(message)
      if (path === 'captions/review') setCaptionFeedback({ ok: true, message })
    } catch (reason) {
      const message = `Save failed: ${reason instanceof Error ? reason.message : 'Your edits are still on this page.'}`
      setError(message)
      if (path === 'captions/review') setCaptionFeedback({ ok: false, message })
    }
    finally { setBusy(false) }
  }
  function navigate(id: string) {
    if (dirty && !window.confirm('Discard unsaved changes in the current form?')) return
    setDirty(false); setSelected(id); setNewFact(null); setError(''); setCaptionFeedback(null)
  }
  function add() {
    if (dirty && !window.confirm('Discard unsaved changes in the current form?')) return
    setNewFact({ id: `lb-20200414-${crypto.randomUUID()}`, statement: '', categories: ['unsupported'], transcript_excerpt: '', source_url: workspace!.meeting.recording_url, location: '', input_supported: 'unknown', completeness: false, status: 'pending', notes: '' })
    setSelected('new'); setDirty(true)
  }
  const fact = newFact || workspace?.facts.find(f => f.id === selected)
  return <main className="admin">
    <header><p className="eyebrow">ONAB · Local administration only</p><h1>Review the reference facts</h1>
      {synthetic ? <p className="error"><strong>Synthetic caption test workspace.</strong> All captions and facts are invented, stored separately and cannot be frozen as real reference data.</p> : <p>Long Beach · April 14, 2020 · Item 39 / 20-0310. Separate from the public benchmark and mock scoring demonstration.</p>}
      <p><a href={synthetic ? '/admin.html' : '/admin.html?synthetic=1'}>{synthetic ? 'Return to the real meeting workspace' : 'Open separate synthetic caption preview'}</a></p>
      <p><a href="/">Public demonstration</a> · <a href="/docs/pilot-phase2-source-preparation.md" target="_blank" rel="noreferrer">Source findings and correction process</a></p>
    </header>
    <p role="status">{message}</p>{error && <p className="error" role="alert">{error}</p>}
    {workspace && <fieldset disabled={busy} className="workspace">
      <label>Human reviewer name<input value={reviewer} onChange={e => setReviewer(e.target.value)} autoComplete="name" /></label>
      <p><strong>Usage: {workspace.source.rights_status}</strong> · Transcript: {workspace.source.transcript_status} · Revision {workspace.revision}{dirty && ' · Unsaved changes'}</p>
      <p>{workspace.facts.filter(f => f.status === 'approved').length} approved / {workspace.facts.length} proposed facts. No minimum quota. Uncertain and rejected facts are excluded from the frozen scoring key.</p>
      <div className="sources"><a href={workspace.meeting.recording_url} target="_blank" rel="noreferrer">Recording ↗</a><a href={workspace.meeting.captions_url} target="_blank" rel="noreferrer">Municipal captions ↗</a><a href={workspace.meeting.minutes_url} target="_blank" rel="noreferrer">Minutes (page 17) ↗</a></div>
      <div className="review-grid"><aside aria-label="Review navigation"><button onClick={() => navigate('source')}>Source and transcript review</button><button onClick={() => navigate('captions')}>Caption ingestion and listening checklist</button><button onClick={() => navigate('runner')}>Model Runner</button><button onClick={() => navigate('evaluation')}>Evaluation</button><button onClick={add}>Add a missing fact</button>
        <ul>{workspace.facts.map(f => <li key={f.id}><button aria-current={selected === f.id ? 'true' : undefined} onClick={() => navigate(f.id)}><strong>{f.id.replace('lb-20200414-', '')} · {f.status}</strong><span>{f.statement}</span></button></li>)}</ul>
      </aside><section aria-label="Selected review form">
        {selected === 'evaluation' ? <Evaluation api={request} reviewer={reviewer} /> : selected === 'runner' ? <ModelRunner api={request} operator={reviewer} /> : selected === 'source' ? <SourceForm key={`source-${workspace.revision}`} initial={workspace.source} save={save} changed={() => setDirty(true)} imported={!!workspace.ingestion} /> : selected === 'captions' ? <CaptionReview key={`captions-${workspace.revision}`} ingestion={workspace.ingestion} cleared={workspace.source.rights_status === 'cleared'} synthetic={synthetic} recording={workspace.meeting.recording_url} save={save} changed={() => { setDirty(true); setCaptionFeedback(null) }} discarded={() => setDirty(false)} dirty={dirty} feedback={captionFeedback} /> : fact && <FactForm key={`${fact.id}-${workspace.revision}`} initial={fact} categories={categories} save={save} changed={() => setDirty(true)} suggestion={workspace.ingestion?.suggestions.find(s => s.fact_id === fact.id)} />}
      </section></div>
      <section className="freeze"><h2>Freeze an approved reference version</h2><p>Freezing preserves an immutable local snapshot of the exact reviewed input, approved facts, category definitions, hashes and review decisions. It does not run models or publish results.</p>
        <label>Freeze notes<textarea value={freezeNotes} onChange={e => setFreezeNotes(e.target.value)} /></label>
        <button disabled={synthetic || dirty || !freezeNotes.trim()} onClick={() => void save('freeze', { notes: freezeNotes })}>Freeze approved reference dataset</button>
        {dirty && <p>Save or discard the current form before freezing.</p>}
        <ul>{workspace.freezes.map(f => <li key={f.version}>{f.version} · {f.frozen_by} · {f.frozen_at}<br /><code>{f.sha256}</code></li>)}</ul>
      </section>
      <details><summary>Saved review history ({workspace.history.length} changes)</summary><ul>{workspace.history.toReversed().map(h => <li key={h.revision}>Revision {h.revision} · {h.action} · {h.reviewer} · {h.at}</li>)}</ul></details>
    </fieldset>}
  </main>
}

