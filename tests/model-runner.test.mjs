import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'

// Real React forms -> isolated FastAPI -> JSON files -> refreshed React. All
// providers are mocked. The helper injects an empty backend environment.
const folder = mkdtempSync(join(tmpdir(), 'onab-runner-regression-'))
const python = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://127.0.0.1:5173/admin.html?synthetic=1&section=runner' })
Object.assign(globalThis, { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true })
Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true })
const { act, createElement } = await import('react')
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, plugins: [react()], server: { middlewareMode: true }, appType: 'custom' })
let root
const executions = []
globalThis.fetch = async (path, options = {}) => {
  if (path.startsWith('/admin/runner/execute')) executions.push(JSON.parse(options.body))
  const result = JSON.parse(execFileSync(python, ['tests/caption-correction-api.py', folder], {
    input: JSON.stringify({ method: options.method || 'GET', path, body: options.body ? JSON.parse(options.body) : undefined,
      headers: { ...options.headers, Origin: 'http://127.0.0.1:5173' } }), encoding: 'utf8',
  }))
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
  assert.ok(document.body.textContent.includes('Model Runner'))
  assert.ok([...control('Execution mode').options].find(option => option.value === 'live').disabled)
  assert.equal(control('Runs per model').value, '1')
  await fill('Human reviewer name', 'Synthetic runner test operator')
  await fill('Runs per model', '2')
  await click('Preview exact input and planned calls')
  assert.ok(document.body.textContent.includes('6 planned mocked calls'))
  assert.ok(control('Exact reporting instructions').value.includes('Write a factual news report for a local newsroom'))
  assert.ok(control('Exact transcript sent').value.includes('fictional motion carries'))
  assert.ok(control('Exact transcript sent').readOnly)
  await act(async () => control('I reviewed the exact input').click())
  await fill('Type RUN MOCK', 'RUN MOCK')
  await click('Run synthetic mocked generation')
  assert.ok(document.body.textContent.includes('6 succeeded'))
  assert.equal(document.querySelectorAll('article').length, 6)
  assert.equal(executions.length, 1)
  assert.ok(executions[0].authorize)
  assert.equal(executions[0].mode, 'mock')
  const ids = [...document.querySelectorAll('article code')].map(node => node.textContent)
  assert.equal(new Set(ids).size, 6)
  await act(async () => root.unmount())
  await mount()
  assert.equal(document.querySelectorAll('article').length, 6)
  for (const id of ids) assert.ok(document.body.textContent.includes(id))
  assert.ok(document.body.textContent.includes('MOCKED RESPONSE — NOT AI-GENERATED'))
  assert.ok(document.body.textContent.includes('MOCKED PROVIDER RESPONSE — NOT AI-GENERATED'))
  // A second batch adds records rather than overwriting the previous six.
  await fill('Human reviewer name', 'Synthetic runner test operator')
  await click('Preview exact input and planned calls')
  await act(async () => control('I reviewed the exact input').click())
  await fill('Type RUN MOCK', 'RUN MOCK')
  await click('Run synthetic mocked generation')
  assert.equal(document.querySelectorAll('article').length, 9)
  for (const id of ids) assert.ok(document.body.textContent.includes(id))
  console.log('Model Runner selection/preview/authorization/mock generation/storage/refresh/history regression passed.')
} finally {
  if (root) await act(async () => root.unmount())
  await server.close()
  dom.window.close()
  rmSync(folder, { recursive: true, force: true })
}
