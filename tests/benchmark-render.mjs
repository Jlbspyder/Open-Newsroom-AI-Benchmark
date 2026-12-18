import assert from 'node:assert/strict'
import { createElement } from 'react'
import { renderToReadableStream } from 'react-dom/server'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'

// Smoke-test actual JSX rendering in both modes without installing a browser.
const server = await createServer({ configFile: false, plugins: [react()], server: { middlewareMode: true }, appType: 'custom' })
try {
  const { default: Explorer, ExplorerData } = await server.ssrLoadModule('/src/benchmark/BenchmarkExplorer.tsx')
  const { syntheticCatalog } = await server.ssrLoadModule('/src/benchmark/synthetic.ts')
  async function html(element) {
    const stream = await renderToReadableStream(element)
    await stream.allReady
    return new Response(stream).text()
  }
  const publicHtml = await html(createElement(Explorer))
  assert.ok(publicHtml.includes('No public benchmark results yet.'))
  assert.ok(!publicHtml.includes('Fictional Model A'))
  assert.ok(!publicHtml.includes('<table'))
  const fixtureHtml = await html(createElement(ExplorerData, { catalog: syntheticCatalog, synthetic: true }))
  assert.ok(fixtureHtml.includes('Synthetic · Category comparison'))
  assert.ok(fixtureHtml.includes('Fictional Model A'))
  assert.ok(fixtureHtml.includes('Captured versus expected key facts'))
  assert.ok(fixtureHtml.includes('Accuracy of who said what'))
  assert.ok(fixtureHtml.includes('The model correctly reported 9 of the 13 numbers and figures checked.'))
  assert.ok(fixtureHtml.includes('The model reproduced 2 of the 3 quotes checked accurately.'))
  assert.ok(fixtureHtml.includes('The model correctly captured 13 of the 20 important facts but missed 7.'))
  assert.ok(fixtureHtml.includes('7 of the 26 factual claims checked were either contradicted by the source or could not be supported by it.'))
  assert.ok(fixtureHtml.includes('Correct claims / claims checked'))
  assert.ok(fixtureHtml.includes('Incorrect or unsupported claims / claims checked'))
  assert.ok(fixtureHtml.includes('The claim could not be substantiated by the supplied source.'))
  assert.ok(fixtureHtml.includes('Release / evaluation criteria'))
  assert.ok(fixtureHtml.includes('Invented source segment s01'))
  assert.ok(fixtureHtml.includes('N/A') || fixtureHtml.includes('0.1-provisional'))
  assert.equal((fixtureHtml.match(/<table/g) ?? []).length, 5)
  const filtered = { ...syntheticCatalog, runs: [syntheticCatalog.runs[0]] }
  const filteredHtml = await html(createElement(ExplorerData, { catalog: filtered, synthetic: true }))
  assert.ok(filteredHtml.includes('The model correctly reported 4 of the 6 numbers and figures checked.'))
  assert.ok(filteredHtml.includes('The model correctly captured 6 of the 10 important facts but missed 4.'))
  assert.ok(filteredHtml.includes('There were no claims that could be assessed in this category.'))
  assert.ok(!filteredHtml.includes('The model correctly reported 9 of the 13 numbers and figures checked.'))

  const zero = structuredClone(filtered)
  const run = zero.runs[0]
  Object.values(run.categories).forEach(metric => Object.assign(metric, { numerator: 0, denominator: 0, uncertain: 4, excluded: 5 }))
  run.factualClaims = { supported: 0, unsupported: 0, contradicted: 0, uncertain: 4, excluded: 5 }
  run.completeness = { captured: 0, expected: 0, uncertain: 4, excluded: 5 }
  const zeroHtml = await html(createElement(ExplorerData, { catalog: zero, synthetic: true }))
  assert.ok(zeroHtml.includes('There were no important facts eligible for this comparison'))
  assert.ok(zeroHtml.includes('4 claims were uncertain and 5 were not included in scoring.'))
  assert.ok(zeroHtml.includes('N/A'))
  assert.ok(!zeroHtml.includes('NaN') && !zeroHtml.includes('Infinity'))
  console.log('Public, synthetic, filtered and zero-claim render checks passed; detailed tables retained.')
} finally {
  await server.close()
}
