import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createElement } from 'react'
import { renderToReadableStream } from 'react-dom/server'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'

// Render the actual admin component with an isolated, ingested synthetic workspace.
// No network, real-source clearance, human approval or persistent workspace changes.
const python = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
const script = `
import json, tempfile
from backend.app.annotations import Store
from backend.app.captions import CaptionWorkflow, Ingest, SYNTHETIC_SEED
with tempfile.TemporaryDirectory() as folder:
    doc = CaptionWorkflow(Store(folder, SYNTHETIC_SEED), synthetic=True).ingest(Ingest(expected_revision=0, reviewer='Synthetic render test'))
    print(json.dumps(doc))
`
const workspace = JSON.parse(execFileSync(python, ['-c', script], { encoding: 'utf8' }))
const server = await createServer({ configFile: false, plugins: [react()], server: { middlewareMode: true }, appType: 'custom' })
try {
  const { default: CaptionReview } = await server.ssrLoadModule('/src/admin/CaptionReview.tsx')
  async function html(props) {
    const stream = await renderToReadableStream(createElement(CaptionReview, { save: async () => {}, changed: () => {}, discarded: () => {}, dirty: false, ...props }))
    await stream.allReady
    return (await new Response(stream).text()).replace(/<!--.*?-->/g, '')
  }
  const synthetic = await html({ ingestion: workspace.ingestion, cleared: true, synthetic: true, recording: workspace.meeting.recording_url })
  assert.ok(synthetic.includes('every caption and proposed fact is invented'))
  assert.ok(synthetic.includes('15 suggested fact excerpts'))
  assert.ok(synthetic.includes('01:12:43.000'))
  assert.ok(synthetic.includes('Confirm wording/check completed'))
  assert.ok(synthetic.includes('Save my corrections'))
  assert.ok(synthetic.includes('Mark unresolved / uncertain'))
  assert.ok(synthetic.includes('Untouched original caption wording'))
  assert.ok(synthetic.includes('scope="col"'))
  assert.ok(synthetic.includes('No semantic') || synthetic.includes('All support judgments remain unchecked.'))
  const blocked = await html({ cleared: false, synthetic: false, recording: 'https://example.org/recording' })
  assert.ok(blocked.includes('Official import is blocked'))
  assert.ok(blocked.includes('<button disabled="">Retrieve official captions'))
  console.log('Synthetic caption checklist rendering and blocked real-import controls passed.')
} finally {
  await server.close()
}
