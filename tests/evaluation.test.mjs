import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'

const folder = mkdtempSync(join(tmpdir(), 'onab-evaluation-regression-'))
const python = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://127.0.0.1:5173/admin.html?synthetic=1&section=evaluation' })
Object.assign(globalThis, { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true })
Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true })
const { act, createElement } = await import('react')
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, plugins: [react()], server: { middlewareMode: true }, appType: 'custom' })
let root
let failed = false
globalThis.fetch = async (path, options = {}) => {
  if (failed && path.includes('evaluation/review')) throw new Error('Synthetic disconnected API')
  const result = JSON.parse(execFileSync(python, ['tests/caption-correction-api.py', folder], {
    input: JSON.stringify({ method: options.method || 'GET', path, body: options.body ? JSON.parse(options.body) : undefined,
      headers: { ...options.headers, Origin: 'http://127.0.0.1:5173' } }), encoding: 'utf8',
  }))
  return new Response(JSON.stringify(result.body), { status: result.status })
}
function control(label, index = 0) {
  const node = [...document.querySelectorAll('label')].filter(node => node.textContent.trim().startsWith(label))[index]?.querySelector('input, textarea, select')
  assert.ok(node, `Missing control: ${label}`)
  return node
}
async function fill(label, value, index = 0) {
  const node = control(label, index)
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), 'value').set.call(node, value)
    node.dispatchEvent(new dom.window.Event(node.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  })
}
async function click(label) {
  const node = [...document.querySelectorAll('button')].find(node => node.textContent === label)
  assert.ok(node, `Missing button: ${label}`)
  await act(async () => node.click())
}
try {
  const { default: Admin } = await server.ssrLoadModule('/src/admin/Review.tsx')
  async function mount() {
    root = createRoot(document.getElementById('root'))
    await act(async () => root.render(createElement(Admin)))
  }
  await mount()
  await fill('Human reviewer name', 'Synthetic evaluation test reviewer')
  await fill('Saved report', 'synthetic-eval-errors')
  await click('Start a separate evaluation')
  await click('Preview evaluation input and cost')
  assert.ok(document.body.textContent.includes('1 planned mocked call'))
  await act(async () => control('I reviewed the input').click())
  await fill('Confirmation phrase', 'RUN MOCK')
  await click('Execute evaluation')
  assert.ok(document.body.textContent.includes('Original automated suggestions'))
  await click('Copy suggestions into human review draft')
  assert.equal(control('Human assessment').value, 'contradicted')
  await fill('Human assessment', 'uncertain')
  await fill('Reviewer notes', 'Check this duration against the recording.')
  failed = true
  await click('Save evaluation progress')
  assert.ok(document.querySelector('[role="alert"]').textContent.includes('Cannot reach'))
  assert.equal(control('Human assessment').value, 'uncertain')
  failed = false
  await click('Save evaluation progress')
  assert.ok(document.body.textContent.includes('Evaluation saved to local storage'))
  const id = control('Resume saved evaluation').value
  await click('Start or resume timing')
  await click('Pause timing')
  await act(async () => root.unmount())
  await mount()
  await fill('Resume saved evaluation', id)
  assert.equal(control('Human assessment').value, 'uncertain')
  assert.ok(document.body.textContent.includes('Original automated suggestions'))
  assert.ok(document.body.textContent.includes('"outcome": "contradicted"'))
  await fill('Human reviewer name', 'Independent synthetic reviewer')
  await fill('Saved report', 'synthetic-eval-errors')
  await fill('Review workflow', 'manual')
  await click('Start a separate evaluation')
  assert.ok(document.body.textContent.includes('Independent mode:'))
  assert.ok(!document.body.textContent.includes('Original automated suggestions'))
  await click('Add a missed claim or split-off claim')
  await fill('Exact report excerpt', 'Repayment would be up to ten years.')
  await fill('Factual statement', 'Repayment would be up to ten years.')
  await fill('Reviewer notes', 'Independent judgment with remaining coverage uncertain.')
  await click('Approve local human assessment')
  assert.ok(document.body.textContent.includes('Final local human assessment saved'))
  await click('Lock independent judgments and reveal automation')
  await click('Preview evaluation input and cost')
  await act(async () => control('I reviewed the input').click())
  await fill('Confirmation phrase', 'RUN MOCK')
  await click('Execute evaluation')
  assert.ok(document.body.textContent.includes('Independent agreement comparison'))
  console.log('Evaluation React/API/storage regression passed: mock execution, correction, errors, refresh, independent review and timing.')
} finally {
  if (root) await act(async () => root.unmount())
  await server.close()
  dom.window.close()
  // This freshly created OS temp directory is the only removal target.
  rmSync(folder, { recursive: true, force: true })
}
