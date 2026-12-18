import type { BenchmarkRun, Catalog } from './data'

// Entirely invented development data. Model names, meetings, dates, evidence and scores
// are fictional. Never export this module through the actual publication catalog.
const run = (release: string, model: string, meeting: string, variant: number): BenchmarkRun => {
  const supported = 9 + variant
  const unsupported = variant % 2 + 1
  const contradicted = 2
  const denominator = supported + unsupported + contradicted
  const categories = {
    quote: { numerator: variant ? 2 : 0, denominator: variant ? 3 : 0, uncertain: 1, excluded: 0 },
    speaker: { numerator: 3 + variant, denominator: 5 + variant, uncertain: 0, excluded: 1 },
    number: { numerator: 4 + variant, denominator: 6 + variant, uncertain: 1, excluded: 0 },
    decision: { numerator: 2 + variant, denominator: 3 + variant, uncertain: 0, excluded: 0 },
    unsupported: { numerator: unsupported + contradicted, denominator, uncertain: 1, excluded: 1 },
  }
  return {
    id: `${release}-${model}-${meeting}`, kind: 'synthetic', review: 'pending', datasetReview: 'synthetic',
    release, model: `Fictional Model ${model}`, modelVersion: release === 'fixture-v1' ? 'dev-1' : 'dev-2',
    meeting: `Fictional ${meeting} Council`, meetingDate: meeting === 'Harbor' ? '2026-01-06' : '2026-01-08',
    task: 'Council transcript-to-report generation', evaluatedAt: release === 'fixture-v1' ? '2026-02-01' : '2026-03-01',
    rubricVersion: '0.1-provisional', inputCondition: 'Synthetic transcript segments; identical condition within each fixture release',
    categories, factualClaims: { supported, unsupported, contradicted, uncertain: 1, excluded: 1 },
    completeness: { captured: 6 + variant, expected: 10, uncertain: 1, excluded: 1 },
    errors: [
      { id: 'decision-error', category: 'decision', status: 'contradicted',
        claim: 'The road repair motion was rejected.',
        explanation: 'Intentional synthetic error: the fixture records passage, not rejection.',
        sourceText: 'SYNTHETIC SOURCE: The road repair motion passed, four votes to one.',
        locator: 'Invented source segment s01; no real council record' },
      { id: 'unsupported-error', category: 'unsupported', status: 'unsupported',
        claim: 'Construction will begin in June.',
        explanation: 'Intentional synthetic error: review of the complete invented input finds no start date. Absence from a fact key alone would not establish this.',
        sourceText: 'SYNTHETIC SOURCE: The council approved road repairs. A construction schedule has not been set.',
        locator: 'Invented source segment s02; no real council record' },
    ],
  }
}

export const syntheticCatalog: Catalog = {
  releases: [
    { id: 'fixture-v1', label: 'Synthetic release v1 (development only)', kind: 'synthetic', approval: 'pending' },
    { id: 'fixture-v2', label: 'Synthetic release v2 (development only)', kind: 'synthetic', approval: 'pending' },
  ],
  runs: ['fixture-v1', 'fixture-v2'].flatMap(release => ['A', 'B'].flatMap((model, i) =>
    ['Harbor', 'Valley'].map((meeting, j) => run(release, model, meeting, i + j)))),
}
