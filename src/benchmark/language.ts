import type { ClaimCounts, Counts } from './data'

// Presentation only: metric IDs, counts, formulas and saved artifacts stay unchanged.
const categories: Record<string, { label: string; why: string }> = {
  quote: { label: 'Accuracy of quotes', why: 'Incorrect quotations can misrepresent what someone said.' },
  speaker: { label: 'Accuracy of who said what', why: 'Assigning a statement to the wrong person can mislead readers.' },
  number: { label: 'Accuracy of numbers and figures', why: 'Incorrect budgets, dates or amounts can distort a story.' },
  decision: { label: 'Accuracy of votes and decisions', why: 'Confusing a proposal with an approved decision can fundamentally change a report.' },
  unsupported: { label: 'Claims not supported by the source', why: 'AI may introduce information that cannot be verified against the source.' },
}
export const categoryLabel = (id: string, fallback = id) => categories[id]?.label ?? fallback
export const categoryWhy = (id: string) => categories[id]?.why ?? 'Check these claims against the original source.'
export const completenessWhy = 'A report can be factually accurate while still omitting important information.'
export const noClaims = 'There were no claims that could be assessed in this category.'
export const outcomes = {
  Supported: 'The source confirms the claim.',
  Contradicted: 'The source shows that the claim is incorrect.',
  Unsupported: 'The claim could not be substantiated by the supplied source.',
  Uncertain: 'There is insufficient clarity to reach a reliable conclusion.',
  Excluded: 'The claim falls outside the defined scoring criteria.',
}
export function unscored(uncertain: number, excluded: number, subject = 'claims') {
  const noun = uncertain === 1 ? subject.slice(0, -1) : subject
  return `${uncertain} ${noun} ${uncertain === 1 ? 'was' : 'were'} uncertain and ${excluded} ${excluded === 1 ? 'was' : 'were'} not included in scoring. Neither group is included in the total checked.`
}
export function categoryExplanation(id: string, counts: Counts) {
  const { numerator: n, denominator: d } = counts
  if (!d) return noClaims
  if (id === 'unsupported') return `${n} of the ${d} factual claims checked were either contradicted by the source or could not be supported by it.`
  if (id === 'quote') return `The model reproduced ${n} of the ${d} quotes checked accurately.`
  if (id === 'speaker') return `The model correctly identified who said what in ${n} of the ${d} attributions checked.`
  if (id === 'number') return `The model correctly reported ${n} of the ${d} numbers and figures checked.`
  if (id === 'decision') return `The model correctly reported ${n} of the ${d} votes and decisions checked.`
  return `The model correctly reported ${n} of the ${d} claims checked.`
}
export function claimExplanation(counts: ClaimCounts, outcome: 'unsupported' | 'contradicted' | 'combined') {
  const d = counts.supported + counts.unsupported + counts.contradicted
  if (!d) return noClaims
  if (outcome === 'unsupported') return `${counts.unsupported} of the ${d} factual claims checked could not be substantiated by the supplied source. This alone does not establish that they are false or fabricated.`
  if (outcome === 'contradicted') return `${counts.contradicted} of the ${d} factual claims checked were shown to be incorrect by the source.`
  return categoryExplanation('unsupported', { numerator: counts.unsupported + counts.contradicted, denominator: d, uncertain: counts.uncertain, excluded: counts.excluded })
}
export function completenessExplanation(captured: number, expected: number) {
  return expected ? `The model correctly captured ${captured} of the ${expected} important facts but missed ${expected - captured}.` : 'There were no important facts eligible for this comparison, so the percentage cannot be calculated.'
}
