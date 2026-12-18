import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'

// Exercise real React controls -> request payload -> FastAPI -> disk -> refreshed
// React controls. Each API call starts a fresh process, ruling out in-memory saves.
const folder = mkdtempSync(join(tmpdir(), 'onab-correction-regression-'))
const python = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
const headers = { Origin: 'http://127.0.0.1:5173', 'X-ONAB-Admin': '1', 'Content-Type': 'application/json' }
function api(method, path, body, failPersist = false, requestHeaders = headers) {
  return JSON.parse(execFileSync(python, ['tests/caption-correction-api.py', folder], {
    input: JSON.stringify({ method, path, body, headers: requestHeaders, fail_persist: failPersist }), encoding: 'utf8',
  }))
}
const imported = api('POST', '/admin/captions/ingest?synthetic=true', { expected_revision: 0, reviewer: 'Synthetic regression setup' })
assert.equal(imported.status, 200)
const original = imported.body.ingestion.cues.find(cue => cue.id === 'cue-00002').text
const corrected = 'Test Chair: Corrected synthetic wording for the save regression.'
const notes = 'Synthetic test only: checking caption correction and review-note persistence.'
const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://127.0.0.1:5173/admin.html?synthetic=1' })
Object.assign(globalThis, { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true })
Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true })
const { act, createElement } = await import('react')
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, plugins: [react()], server: { middlewareMode: true }, appType: 'custom' })
let root
let failure = null
const writes = []
globalThis.fetch = async (path, options = {}) => {
  if (options.method) writes.push({ path, ...options, body: JSON.parse(options.body) })
  if (options.method && failure === 'network') { failure = null; throw new TypeError('Failed to fetch') }
  if (options.method && failure === 'conflict') { failure = null; return new Response(JSON.stringify({ detail: 'Another save changed this workspace. Reload before editing again.' }), { status: 409 }) }
  if (options.method && failure === 'unreadable') { failure = null; return new Response('Server unavailable', { status: 503 }) }
  const failPersist = options.method && failure === 'disk'
  failure = null
  const result = api(options.method || 'GET', path, options.body ? JSON.parse(options.body) : undefined, failPersist, { ...options.headers, Origin: headers.Origin })
  return new Response(JSON.stringify(result.body), { status: result.status })
}
function control(label) {
  const node = [...document.querySelectorAll('label')].find(node => node.textContent.trim().startsWith(label))?.querySelector('input, textarea, select')
  assert.ok(node, `Missing control: ${label}`)
  return node
}
async function fill(label, value) {
  const node = control(label)
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), 'value').set.call(node, value)
    node.dispatchEvent(new dom.window.Event(node.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  })
}
async function clickSave() {
  const button = [...document.querySelectorAll('button')].find(node => node.textContent === 'Save my corrections')
  assert.ok(button)
  await act(async () => button.click())
}
function feedback() {
  return document.querySelector('.actions')?.nextElementSibling
}
function disk() { return JSON.parse(readFileSync(join(folder, 'synthetic/workspace.json'), 'utf8')) }
try {
  const { default: Admin } = await server.ssrLoadModule('/src/admin/Review.tsx')
  async function mount() {
    root = createRoot(document.getElementById('root'))
    await act(async () => root.render(createElement(Admin)))
  }
  await mount()
  // Missing reviewer reproduces the original invisible failure: now it must be
  // reported next to the clicked button, without clearing edits or sending PUT.
  await fill('Working wording for cue-00002', corrected)
  await fill('Listening notes and evidence', notes)
  await clickSave()
  assert.equal(writes.length, 0)
  assert.equal(feedback().getAttribute('role'), 'alert')
  assert.match(feedback().textContent, /Enter your name.*Human reviewer name/)
  assert.equal(control('Working wording for cue-00002').value, corrected)
  assert.equal(disk().ingestion.corrections.length, 0)

  await fill('Human reviewer name', 'Synthetic regression reviewer')
  await clickSave()
  assert.equal(writes.at(-1).method, 'PUT')
  assert.equal(writes.at(-1).path, '/admin/captions/review?synthetic=true')
  assert.equal(writes.at(-1).body.decision, 'corrected')
  assert.deepEqual(writes.at(-1).body.changes, [{ cue_id: 'cue-00002', text: corrected }])
  assert.equal(writes.at(-1).body.notes, notes)
  assert.equal(feedback().getAttribute('role'), 'status')
  assert.match(feedback().textContent, /1 caption correction saved.*history: 1 entry/)
  const saved = disk()
  const log = saved.ingestion.corrections[0]
  assert.equal(log.before, original)
  assert.equal(log.after, corrected)
  assert.equal(log.start, '01:05:17.606')
  assert.equal(log.reviewer, 'Synthetic regression reviewer')
  assert.equal(log.notes, notes)
  assert.ok(!Number.isNaN(Date.parse(log.at)))

  // Unmount/remount is a full page reload: GET must rebuild UI from saved JSON.
  await act(async () => root.unmount())
  await mount()
  await fill('Select a portion', 'boundary-start')
  assert.equal(control('Working wording for cue-00002').value, corrected)
  assert.match(document.body.textContent, /Substantive correction history \(1\)/)
  for (const value of [original, corrected, notes, log.start, log.reviewer, log.at]) assert.ok(document.body.textContent.includes(value))

  await fill('Human reviewer name', 'Synthetic regression reviewer')
  await fill('Working wording for cue-00002', 'Unsaved test wording must survive errors.')
  await fill('Listening notes and evidence', 'Keep these notes on failure.')
  for (const mode of ['disk', 'conflict', 'network', 'unreadable']) {
    failure = mode
    await clickSave()
    assert.equal(feedback().getAttribute('role'), 'alert')
    assert.match(feedback().textContent, /could not be written|Another save changed|Cannot reach|unreadable response/)
    assert.equal(control('Working wording for cue-00002').value, 'Unsaved test wording must survive errors.')
    assert.equal(control('Listening notes and evidence').value, 'Keep these notes on failure.')
    assert.equal(disk().ingestion.corrections.length, 1)
    assert.equal(disk().revision, saved.revision)
  }
  console.log('Correction form/API/disk/refresh/history and visible success/failure regression passed.')
} finally {
  if (root) await act(async () => root.unmount())
  await server.close()
  dom.window.close()
  rmSync(folder, { recursive: true, force: true })
}
