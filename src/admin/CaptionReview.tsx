import { useState } from 'react'

type Cue = { id: string; original: string; text: string; selected: boolean; start_ms: number; end_ms: number }
type Flag = { id: string; kind: string; start: string; end: string; question: string; cue_ids: string[]; decision: string; notes: string; reviewer: string | null }
export type Suggestion = { fact_id: string; status: string; excerpt: string; location: string; method: string }
export type CaptionIngestion = {
  kind: string; source_url: string; raw_sha256: string; raw_file: string; retrieved_at: string;
  start: string; end: string; cues: Cue[]; flags: Flag[]; suggestions: Suggestion[];
  formatting_changes: number;
  corrections: { cue_id: string; start: string; end: string; before: string; after: string; reviewer: string; notes: string; at: string }[];
}
type Save = (path: string, body: object) => Promise<void>
type SaveFeedback = { ok: boolean; message: string } | null
function seconds(time: string) { return time.split(':').reduce((total, value) => total * 60 + Number(value), 0) }
function cueTime(ms: number) { return new Date(ms).toISOString().slice(11, 23) }

function ListeningItem({ flag, cues, recording, save, changed, feedback }: { flag: Flag; cues: Cue[]; recording: string; save: Save; changed: () => void; feedback: SaveFeedback }) {
  const [edits, setEdits] = useState<Record<string, string>>({})
  const [notes, setNotes] = useState(flag.notes)
  const selected = cues.filter(cue => flag.cue_ids.includes(cue.id))
  let originalLink: string | undefined
  if (/^https?:\/\//.test(recording)) {
    const url = new URL(recording)
    url.searchParams.set('entrytime', String(seconds(flag.start)))
    url.searchParams.set('stoptime', String(seconds(flag.end)))
    originalLink = url.toString()
  }
  return <form onSubmit={event => {
    event.preventDefault()
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null
    const changes = selected.filter(cue => edits[cue.id] !== undefined && edits[cue.id] !== cue.text).map(cue => ({ cue_id: cue.id, text: edits[cue.id] }))
    void save('captions/review', { flag_id: flag.id, decision: button?.value || (changes.length ? 'corrected' : 'confirmed'), notes, changes })
  }}>
    <h3>{flag.start}–{flag.end} · {flag.kind}</h3><p>{flag.question}</p>
    {originalLink && <a href={originalLink} target="_blank" rel="noreferrer">Open recording at this portion ↗</a>}
    <p>Saved decision: <strong>{flag.decision}</strong>{flag.reviewer && ` · ${flag.reviewer}`}</p>
    {!selected.length && <p>No captions were found in this review window. Listen to the recording; no evidence has been invented.</p>}
    <details><summary>Read or correct the {selected.length} caption cues in this window</summary>
      {selected.map(cue => <div className="caption-cue" key={cue.id}>
        <p><strong>{cueTime(cue.start_ms)}–{cueTime(cue.end_ms)}</strong> · {cue.id}{!cue.selected && ' · Neighbouring context, outside model input'}</p>
        <details><summary>Untouched original caption wording</summary><pre>{cue.original}</pre></details>
        <label>Working wording for {cue.id}<textarea value={edits[cue.id] ?? cue.text} onChange={event => { setEdits({ ...edits, [cue.id]: event.target.value }); changed() }} /></label>
      </div>)}
    </details>
    <label>Listening notes and evidence for your decision<textarea required value={notes} onChange={event => { setNotes(event.target.value); changed() }} /></label>
    <p className="help">Confirm only after listening. To correct wording, edit its cue and explain why. Preserve uncertainty explicitly; no missing words or speaker names are supplied automatically. To change the selected boundaries, use the range controls above.</p>
    <div className="actions"><button type="submit" name="decision" value="confirmed">Confirm wording/check completed</button><button type="submit" name="decision" value="corrected">Save my corrections</button><button type="submit" name="decision" value="uncertain">Mark unresolved / uncertain</button></div>
    {feedback && <p className={feedback.ok ? undefined : 'error'} role={feedback.ok ? 'status' : 'alert'}>{feedback.message}</p>}
    <p className="help">These decisions do not approve reference facts or mark the whole transcript human-reviewed. Corrections reset overlapping checklist decisions and all fact input-support checks.</p>
  </form>
}

export default function CaptionReview({ ingestion, cleared, synthetic, recording, save, changed, discarded, dirty, feedback = null }: { ingestion?: CaptionIngestion; cleared: boolean; synthetic: boolean; recording: string; save: Save; changed: () => void; discarded: () => void; dirty: boolean; feedback?: SaveFeedback }) {
  const [start, setStart] = useState(ingestion?.start || '01:05:17.606')
  const [end, setEnd] = useState(ingestion?.end || '01:12:35.946')
  const [flagId, setFlagId] = useState(ingestion?.flags.find(flag => flag.decision === 'pending')?.id || ingestion?.flags[0]?.id || '')
  const [reviewDirty, setReviewDirty] = useState(false)
  const active = ingestion?.flags.find(flag => flag.id === flagId)
  return <div>
    <h2>Caption ingestion and listening checklist</h2>
    <p>{synthetic ? 'Synthetic preview: every caption and proposed fact is invented. There is no real recording to verify.' : 'Fetch captions from the fixed official municipal endpoint after saving applicable usage clearance. No model or paid transcription service is used.'}</p>
    {!cleared && <p className="error">Official import is blocked until the source usage decision is saved as cleared with evidence. Use the synthetic preview to test the workflow.</p>}
    <form onSubmit={event => {
      event.preventDefault()
      if (reviewDirty && !window.confirm('Re-extracting will discard unsaved listening notes or cue edits. Continue?')) return
      void save('captions/ingest', { start, end })
    }}>
      <label>Proposed range start (HH:MM:SS.mmm)<input required value={start} onChange={event => { setStart(event.target.value); changed() }} /></label>
      <label>Proposed range end, including final decision<input required value={end} onChange={event => { setEnd(event.target.value); changed() }} /></label>
      <button disabled={!cleared}>{ingestion ? 'Re-extract saved captions with these boundaries' : synthetic ? 'Import synthetic captions and propose evidence' : 'Retrieve official captions and propose evidence'}</button>
      <p className="help">Whole overlapping cues are retained. Existing cue corrections survive boundary changes, but checklist decisions and transcript review reset. Original VTT bytes are preserved locally; nothing is published.</p>
    </form>
    {ingestion && <>
      <p><strong>{ingestion.cues.filter(cue => cue.selected).length} input cues</strong> · {ingestion.formatting_changes} formatting changes · {ingestion.suggestions.filter(s => s.status === 'proposed').length} suggested fact excerpts. All support judgments remain unchecked.</p>
      <details><summary>Original caption provenance</summary><p>{ingestion.kind} · {ingestion.retrieved_at}</p><p>Local original: <code>{ingestion.raw_file}</code></p><p>SHA-256: <code>{ingestion.raw_sha256}</code></p></details>
      <p>The checklist targets known review risks and detected timing problems. It cannot identify every transcription error. Listen to the complete selected discussion before reviewing the transcript.</p>
      <label>Select a portion to listen to<select value={flagId} onChange={event => {
        if (dirty && !window.confirm('Discard unsaved changes in this form?')) return
        setStart(ingestion.start); setEnd(ingestion.end); setReviewDirty(false); discarded(); setFlagId(event.target.value)
      }}>{ingestion.flags.map(flag => <option key={flag.id} value={flag.id}>{flag.start}–{flag.end} · {flag.kind} · {flag.decision}</option>)}</select></label>
      {active && <ListeningItem key={active.id} flag={active} cues={ingestion.cues} recording={recording} save={save} changed={() => { setReviewDirty(true); changed() }} feedback={feedback} />}
      <details><summary>Complete timestamped checklist ({ingestion.flags.length})</summary><table><thead><tr><th scope="col">Listen from–to</th><th scope="col">Check</th><th scope="col">Decision</th></tr></thead><tbody>{ingestion.flags.map(flag => <tr key={flag.id}><td>{flag.start}–{flag.end}</td><td>{flag.question}</td><td>{flag.decision}</td></tr>)}</tbody></table></details>
      <details><summary>Substantive correction history ({ingestion.corrections.length})</summary>{ingestion.corrections.map((change, index) => <div className="caption-cue" key={index}>
        <p>{change.start}–{change.end} · {change.reviewer} · {change.at}</p><p>Before: {change.before}</p><p>After: {change.after}</p><p>Reason: {change.notes}</p>
      </div>)}</details>
    </>}
  </div>
}
