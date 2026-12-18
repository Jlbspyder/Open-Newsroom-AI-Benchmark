import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { aggregate, filterRuns, modelKey, percentage, publicCatalog, unequalCoverage } from '../src/benchmark/data.ts'
import type { BenchmarkRun, Catalog } from '../src/benchmark/data.ts'
import { syntheticCatalog } from '../src/benchmark/synthetic.ts'
import { categoryExplanation, claimExplanation, completenessExplanation, noClaims, unscored } from '../src/benchmark/language.ts'

const actual = (): BenchmarkRun => ({ ...structuredClone(syntheticCatalog.runs[0]), kind: 'actual', review: 'approved', datasetReview: 'human_verified' })

test('public catalog excludes every synthetic fixture even if approval is changed', () => {
  const fixture = structuredClone(syntheticCatalog)
  fixture.releases.forEach(r => { r.approval = 'approved' })
  fixture.runs.forEach(r => { r.review = 'approved' })
  assert.deepEqual(publicCatalog(fixture), { releases: [], runs: [] })
})

test('only actual approved releases and human-verified approved runs may appear', () => {
  const catalog: Catalog = { releases: [{ id: 'fixture-v1', label: 'Test only', kind: 'actual', approval: 'approved' }], runs: [actual()] }
  assert.equal(publicCatalog(catalog).runs.length, 1)
  for (const change of [{ kind: 'synthetic' }, { review: 'pending' }, { datasetReview: 'synthetic' }, { release: 'unknown' }]) {
    assert.equal(publicCatalog({ ...catalog, runs: [{ ...actual(), ...change } as BenchmarkRun] }).runs.length, 0)
  }
  catalog.releases[0].approval = 'pending'
  assert.equal(publicCatalog(catalog).runs.length, 0)
})

test('release, model version and meeting filters intersect without pooling releases', () => {
  const first = syntheticCatalog.runs[0]
  const filters = { release: first.release, model: modelKey(first), meeting: first.meeting, category: 'all' }
  assert.deepEqual(filterRuns(syntheticCatalog.runs, filters).map(r => r.id), [first.id])
  assert.equal(filterRuns(syntheticCatalog.runs, { ...filters, meeting: 'missing' }).length, 0)
  assert.equal(filterRuns(syntheticCatalog.runs, { ...filters, category: 'quote' }).length, 1)
})

test('rates use summed denominators, not a mean of rates; zero denominators are N/A', () => {
  const a = structuredClone(syntheticCatalog.runs[0])
  const b = structuredClone(a)
  a.categories.number = { numerator: 1, denominator: 1, uncertain: 2, excluded: 1 }
  b.categories.number = { numerator: 0, denominator: 9, uncertain: 1, excluded: 3 }
  const grouped = aggregate([a, b], ['number', 'quote'])[0]
  assert.equal(percentage(grouped.categories.number.numerator, grouped.categories.number.denominator), 10)
  assert.equal(grouped.categories.number.uncertain, 3)
  assert.equal(grouped.categories.number.excluded, 4)
  assert.equal(percentage(0, 0), null)
  assert.equal(grouped.categories.quote.denominator, 0)
})

test('versions stay separate and unequal meeting/repeat coverage is detected', () => {
  const a = structuredClone(syntheticCatalog.runs[0])
  const b = { ...structuredClone(a), modelVersion: 'another-version' }
  assert.equal(aggregate([a, b], ['decision']).length, 2)
  assert.equal(unequalCoverage([a, b]), false)
  assert.equal(unequalCoverage([a, b, a]), true)
})

test('fixture counts and key fact recall are consistent; errors are an explicit subset', () => {
  for (const run of syntheticCatalog.runs) {
    const c = run.factualClaims
    assert.equal(run.categories.unsupported.denominator, c.supported + c.unsupported + c.contradicted)
    assert.equal(run.categories.unsupported.numerator, c.unsupported + c.contradicted)
    assert.ok(run.completeness.captured <= run.completeness.expected)
    for (const metric of Object.values(run.categories)) {
      assert.ok(metric.numerator <= metric.denominator)
      assert.ok(Object.values(metric).every(n => Number.isInteger(n) && n >= 0))
    }
    assert.ok(run.errors.every(error => error.sourceText.startsWith('SYNTHETIC SOURCE:')))
  }
  const selected = filterRuns(syntheticCatalog.runs, { release: 'fixture-v1', model: 'all', meeting: 'all', category: 'all' })
  const totals = aggregate(selected, ['unsupported'])
  assert.equal(totals.length, 2)
  assert.equal(totals[0].completeness.expected, 20)
  assert.equal(totals[0].completeness.captured, 13)
})

test('plain-English accuracy and error explanations use the correct counts and meanings', () => {
  const counts = { numerator: 2, denominator: 3, uncertain: 1, excluded: 2 }
  assert.equal(categoryExplanation('quote', counts), 'The model reproduced 2 of the 3 quotes checked accurately.')
  assert.equal(categoryExplanation('number', { ...counts, numerator: 9, denominator: 13 }), 'The model correctly reported 9 of the 13 numbers and figures checked.')
  assert.equal(categoryExplanation('unsupported', { ...counts, numerator: 7, denominator: 26 }), '7 of the 26 factual claims checked were either contradicted by the source or could not be supported by it.')
  assert.match(categoryExplanation('speaker', counts), /correctly identified who said what in 2 of the 3/)
  assert.match(categoryExplanation('decision', counts), /2 of the 3 votes and decisions/)
  assert.equal(completenessExplanation(13, 20), 'The model correctly captured 13 of the 20 important facts but missed 7.')
})

test('zero checked claims stay N/A even with uncertain or excluded cases', () => {
  const counts = { numerator: 0, denominator: 0, uncertain: 4, excluded: 5 }
  assert.equal(categoryExplanation('quote', counts), noClaims)
  assert.equal(categoryExplanation('unsupported', counts), noClaims)
  assert.equal(claimExplanation({ supported: 0, contradicted: 0, unsupported: 0, uncertain: 4, excluded: 5 }, 'combined'), noClaims)
  assert.match(unscored(4, 5), /4 claims were uncertain and 5 were not included in scoring/)
  assert.match(completenessExplanation(0, 0), /no important facts eligible/)
})

test('unsupported is not described as proven false; uncertain and excluded are outside the checked total', () => {
  const counts = { supported: 19, unsupported: 3, contradicted: 4, uncertain: 6, excluded: 7 }
  assert.match(claimExplanation(counts, 'unsupported'), /^3 of the 26/)
  assert.match(claimExplanation(counts, 'unsupported'), /does not establish that they are false or fabricated/)
  assert.match(claimExplanation(counts, 'contradicted'), /^4 of the 26.*shown to be incorrect/)
  assert.match(claimExplanation(counts, 'combined'), /^7 of the 26/)
  assert.equal(completenessExplanation(0, 8), 'The model correctly captured 0 of the 8 important facts but missed 8.')
  assert.equal(completenessExplanation(8, 8), 'The model correctly captured 8 of the 8 important facts but missed 0.')
})

test('explanations recompute from filtered totals without changing scoring data', () => {
  const before = JSON.stringify(syntheticCatalog)
  const filters = { release: 'fixture-v1', model: modelKey(syntheticCatalog.runs[0]), meeting: 'all', category: 'all' }
  const all = aggregate(filterRuns(syntheticCatalog.runs, filters), ['number'])[0]
  const single = aggregate(filterRuns(syntheticCatalog.runs, { ...filters, meeting: syntheticCatalog.runs[0].meeting }), ['number'])[0]
  assert.match(categoryExplanation('number', all.categories.number), /9 of the 13/)
  assert.match(categoryExplanation('number', single.categories.number), /4 of the 6/)
  assert.equal(completenessExplanation(all.completeness.captured, all.completeness.expected), 'The model correctly captured 13 of the 20 important facts but missed 7.')
  assert.equal(completenessExplanation(single.completeness.captured, single.completeness.expected), 'The model correctly captured 6 of the 10 important facts but missed 4.')
  assert.equal(JSON.stringify(syntheticCatalog), before)
})
