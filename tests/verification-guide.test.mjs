import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

test('printing opens a standalone guide rather than printing the application', () => {
  const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  const guide = readFileSync(new URL('../public/verification-guide.html', import.meta.url), 'utf8')
  assert.ok(app.includes('verification-guide.html'))
  assert.ok(!app.includes('window.print()'))
  assert.ok(guide.includes('window.print()'))
  assert.ok(guide.includes('Council-report verification guide'))
  assert.equal((guide.match(/<li>/g) ?? []).length, 6)
  assert.ok(guide.includes('Before publication'))
  assert.ok(guide.includes('does not establish that it is false or fabricated'))
  assert.ok(!guide.includes('Before you trust the summary'))
  assert.ok(!guide.includes('Fictional Model'))
})
