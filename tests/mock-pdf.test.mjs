import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

test('public mock download is a PDF generated from current saved results', () => {
  const pdf = readFileSync(new URL('../public/downloads/mock-results.pdf', import.meta.url))
  assert.equal(pdf.subarray(0, 5).toString(), '%PDF-')
  const hash = createHash('sha256')
  for (const file of ['results/mock/demo.json', 'data/fixtures/council-demo.json', 'scripts/export_mock_pdf.py']) {
    hash.update(readFileSync(new URL(`../${file}`, import.meta.url)))
  }
  assert.ok(pdf.includes(Buffer.from(`source-sha256:${hash.digest('hex')}`)), 'Regenerate the PDF after changing saved data or the exporter')
  const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  assert.ok(app.includes('downloads/mock-results.pdf'))
  assert.ok(!app.includes('download="mock-scoring-demo.json"'))
})
