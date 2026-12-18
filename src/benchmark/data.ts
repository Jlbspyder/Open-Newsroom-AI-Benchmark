export type Counts = { numerator: number; denominator: number; uncertain: number; excluded: number }
export type ClaimCounts = { supported: number; unsupported: number; contradicted: number; uncertain: number; excluded: number }
export type EvidenceError = {
  id: string; category: string; status: 'unsupported' | 'contradicted'; claim: string;
  explanation: string; sourceText: string; locator: string; sourceUrl?: string
}
export type BenchmarkRun = {
  id: string; kind: 'actual' | 'synthetic'; review: 'approved' | 'pending';
  datasetReview: 'human_verified' | 'synthetic'; release: string;
  model: string; modelVersion: string; meeting: string; meetingDate: string;
  task: string; evaluatedAt: string; rubricVersion: string; inputCondition: string;
  categories: Record<string, Counts>; factualClaims: ClaimCounts;
  completeness: { captured: number; expected: number; uncertain: number; excluded: number };
  errors: EvidenceError[]
}
export type Release = { id: string; label: string; kind: 'actual' | 'synthetic'; approval: 'approved' | 'pending' }
export type Catalog = { releases: Release[]; runs: BenchmarkRun[] }
export type Filters = { release: string; model: string; meeting: string; category: string }

export const modelKey = (run: BenchmarkRun) => JSON.stringify([run.model, run.modelVersion])
export const modelLabel = (run: BenchmarkRun) => `${run.model} · ${run.modelVersion}`
export const percentage = (n: number, d: number) => d ? n / d * 100 : null
export const formatPercent = (n: number, d: number) => d ? `${(n / d * 100).toFixed(1)}%` : 'N/A'

// Fail closed: the public view never accepts fixtures, unapproved releases or unreviewed inputs.
export function publicCatalog(catalog: Catalog): Catalog {
  const releases = catalog.releases.filter(r => r.kind === 'actual' && r.approval === 'approved')
  const ids = new Set(releases.map(r => r.id))
  return { releases, runs: catalog.runs.filter(r => ids.has(r.release) && r.kind === 'actual' &&
    r.review === 'approved' && r.datasetReview === 'human_verified') }
}

export function filterRuns(runs: BenchmarkRun[], filters: Filters) {
  return runs.filter(r => r.release === filters.release &&
    (filters.model === 'all' || modelKey(r) === filters.model) &&
    (filters.meeting === 'all' || r.meeting === filters.meeting))
}

export function aggregate(runs: BenchmarkRun[], categoryIds: string[]) {
  const groups = new Map<string, BenchmarkRun[]>()
  for (const run of runs) {
    const key = modelKey(run)
    groups.set(key, [...(groups.get(key) ?? []), run])
  }
  return [...groups.entries()].map(([key, selected]) => {
    const sum = (get: (r: BenchmarkRun) => number) => selected.reduce((total, r) => total + get(r), 0)
    return {
      key, label: modelLabel(selected[0]), runs: selected.length,
      meetings: new Set(selected.map(r => r.meeting)).size,
      categories: Object.fromEntries(categoryIds.map(id => [id, {
        numerator: sum(r => r.categories[id]?.numerator ?? 0),
        denominator: sum(r => r.categories[id]?.denominator ?? 0),
        uncertain: sum(r => r.categories[id]?.uncertain ?? 0),
        excluded: sum(r => r.categories[id]?.excluded ?? 0),
      }])),
      factualClaims: {
        supported: sum(r => r.factualClaims.supported), unsupported: sum(r => r.factualClaims.unsupported),
        contradicted: sum(r => r.factualClaims.contradicted), uncertain: sum(r => r.factualClaims.uncertain),
        excluded: sum(r => r.factualClaims.excluded),
      },
      completeness: { captured: sum(r => r.completeness.captured), expected: sum(r => r.completeness.expected),
        uncertain: sum(r => r.completeness.uncertain), excluded: sum(r => r.completeness.excluded) },
    }
  })
}

// Avoid implying a fair comparison when a filter leaves models with different coverage.
export function unequalCoverage(runs: BenchmarkRun[]) {
  const groups = new Map<string, Record<string, number>>()
  for (const run of runs) {
    const counts = groups.get(modelKey(run)) ?? {}
    counts[run.meeting] = (counts[run.meeting] ?? 0) + 1
    groups.set(modelKey(run), counts)
  }
  const signatures = [...groups.values()].map(counts => JSON.stringify(Object.entries(counts).sort()))
  return new Set(signatures).size > 1
}
