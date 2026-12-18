"""Local provisional evaluations; never calculates or publishes benchmark scores."""
import copy
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Literal

from pydantic import Field

from .annotations import Fields, ROOT, Conflict, fingerprint, now
from .runner import Runner, PlanRequest, ExecuteRequest, text_hash, write_json
from .providers import Generation, mock_generate
from .scoring import load
from .captions import timestamp

CATEGORIES = {c['id'] for c in load(ROOT / 'data/categories.json')['categories']}
OUTCOMES = Literal['supported', 'contradicted', 'unsupported', 'uncertain', 'not_assessable']
COVERAGE = Literal['accurate', 'partial', 'inaccurate', 'omitted', 'uncertain']
LOCK = threading.RLock()
FIXTURE = ROOT / 'data/fixtures/evaluation-synthetic.json'
PROMPT = ROOT / 'data/prompts/evaluation-v1.json'


class Evidence(Fields):
    excerpt: str = Field(min_length=1, max_length=20000)
    cue_id: str
    timestamp: str


class Claim(Fields):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,80}$')
    excerpt: str = Field(min_length=1, max_length=10000)
    start: int = Field(ge=0)
    end: int = Field(ge=1)
    statement: str = Field(min_length=1, max_length=10000)
    categories: list[str] = Field(min_length=1, max_length=5)
    entities: list[str]
    numbers: list[str]
    dates: list[str]
    quotations: list[str]


class Assessment(Fields):
    claim_id: str
    outcome: OUTCOMES
    reference_ids: list[str]
    evidence: list[Evidence]
    explanation: str = Field(min_length=1, max_length=10000)
    categories: list[str]
    investigation_required: bool


class Coverage(Fields):
    fact_id: str
    outcome: COVERAGE
    report_excerpt: str
    explanation: str = Field(min_length=1, max_length=10000)


class Decisions(Fields):
    claims: list[Claim] = Field(max_length=500)
    assessments: list[Assessment] = Field(max_length=500)
    coverage: list[Coverage] = Field(max_length=500)


class Start(Fields):
    report_id: str = Field(max_length=100)
    mode: Literal['manual', 'assisted']
    reviewer: str = Field(min_length=1, max_length=200)


class EvaluationPlan(Fields):
    id: str = Field(pattern=r'^[a-f0-9]{32}$')
    model_id: str = Field(max_length=100)


class Review(Fields):
    id: str = Field(pattern=r'^[a-f0-9]{32}$')
    expected_revision: int = Field(ge=0)
    reviewer: str = Field(min_length=1, max_length=200)
    action: Literal['save', 'approve', 'reveal', 'start_timer', 'pause_timer'] = 'save'
    decisions: Decisions | None = None
    notes: str = Field(default='', max_length=10000)


def validate_decisions(value, source):
    result = Decisions.model_validate(value).model_dump()
    report, transcript = source['report'], source['transcript']
    claims = {c['id']: c for c in result['claims']}
    if len(claims) != len(result['claims']):
        raise ValueError('Duplicate claim IDs.')
    facts = {f['id']: f for f in source['facts']}
    cues = {c['id']: c for c in source['cues']}
    for c in claims.values():
        if report[c['start']:c['end']] != c['excerpt'] or not 0 <= c['start'] < c['end'] <= len(report):
            raise ValueError('Claim excerpt and character offsets must match the original report exactly (Unicode code points).')
        if not set(c['categories']) <= CATEGORIES or len(set(c['categories'])) != len(c['categories']):
            raise ValueError('Unknown or duplicate evaluation category.')
        if any(q not in c['excerpt'] for q in c['quotations']):
            raise ValueError('A quoted phrase is absent from the report excerpt.')
    ids = [a['claim_id'] for a in result['assessments']]
    if len(ids) != len(set(ids)) or set(ids) != set(claims):
        raise ValueError('Exactly one assessment is required for each claim.')
    for a in result['assessments']:
        if set(a['categories']) != set(claims[a['claim_id']]['categories']) or not set(a['reference_ids']) <= facts.keys():
            raise ValueError('Assessment category or reference mapping is invalid.')
        if a['outcome'] in {'supported', 'contradicted'} and not a['evidence']:
            raise ValueError('Supported and contradicted decisions require exact evidence.')
        for e in a['evidence']:
            cue = cues.get(e['cue_id'])
            if (e['excerpt'] not in transcript or not cue or e['excerpt'] not in cue['text'] or e['timestamp'] != cue['timestamp']):
                raise ValueError('Evidence excerpt, cue ID or timestamp does not match the exact supplied transcript.')
    important = {f['id'] for f in facts.values() if f.get('completeness') and f.get('input_supported') in (True, 'yes')}
    coverage_ids = [c['fact_id'] for c in result['coverage']]
    if len(coverage_ids) != len(set(coverage_ids)) or set(coverage_ids) != important:
        raise ValueError('Coverage must assess each input-supported important fact exactly once.')
    for c in result['coverage']:
        if c['report_excerpt'] and c['report_excerpt'] not in report:
            raise ValueError('Coverage excerpt is absent from the report.')
        if c['outcome'] in {'accurate', 'partial', 'inaccurate'} and not c['report_excerpt']:
            raise ValueError('A covered fact needs a report excerpt.')
    return result


def normal(value):
    return re.sub(r'[^\w\s]', '', value.casefold()).split()


def numbers(value):
    # Equivalent lexical representations only; entity/units/conditions still need review.
    value = value.casefold()
    words = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split()
    for i, word in enumerate(words):
        value = re.sub(r'\b' + word + r'\b', str(i), value)
    value = re.sub(r'(\d)\s*(?:percent|per cent)', r'\1%', value)
    return re.findall(r'\d+(?:\.\d+)?%?', value.replace(',', ''))


def deterministic(decisions, source):
    rows = []
    for c in decisions['claims']:
        a = next(a for a in decisions['assessments'] if a['claim_id'] == c['id'])
        evidence = ' '.join(e['excerpt'] for e in a['evidence'])
        checks = []
        if 'number' in c['categories'] or 'decision' in c['categories']:
            missing = [n for n in numbers(c['statement']) if n not in numbers(evidence)]
            checks.append({'kind': 'number/decision', 'result': 'review', 'detail': 'Numbers absent from cited context: ' + ', '.join(missing) if missing else 'Lexical numbers match or none found; verify programme, units, vote action, negation and conditions. No automatic verdict.', 'potential_disagreement': bool(missing and a['outcome'] == 'supported')})
        for quote in c['quotations']:
            matched = ' '.join(normal(quote)) in ' '.join(normal(evidence))
            checks.append({'kind': 'direct quote', 'result': 'lexical_match' if matched else 'review', 'detail': 'Punctuation/whitespace normalised. ' + ('Wording matches cited evidence; check attribution.' if matched else 'Wording differs or evidence is missing.'), 'potential_disagreement': not matched and a['outcome'] == 'supported'})
        if 'speaker' in c['categories']:
            speakers = [q.get('speaker') for q in source['cues'] if q['id'] in {e['cue_id'] for e in a['evidence']} and q.get('speaker_verified')]
            conflict = bool(speakers and c['entities'] and not set(speakers) & set(c['entities']))
            checks.append({'kind': 'speaker', 'result': 'review', 'detail': f'Explicitly verified speakers in cited cues: {speakers}. Check statement attribution; no identity inferred from anonymous captions.', 'potential_disagreement': conflict and a['outcome'] == 'supported'})
        rows.append({'claim_id': c['id'], 'checks': checks})
    return rows


def reliability(automatic, human):
    auto = {a['claim_id']: a for a in automatic['assessments']}
    truth = {a['claim_id']: a for a in human['assessments']}
    eligible = {'supported', 'contradicted', 'unsupported'}
    matched = [(k, k) for k in auto.keys() & truth.keys()]
    used_a, used_h = {a for a, h in matched}, {h for a, h in matched}
    # Independent reviewers create their own IDs. Match uniquely identical atomic
    # spans/statements, never guess a semantic alignment for combined/split claims.
    for ac in automatic['claims']:
        if ac['id'] in used_a:
            continue
        candidates = [hc for hc in human['claims'] if hc['id'] not in used_h and
                      (hc['start'], hc['end'], normal(hc['statement'])) == (ac['start'], ac['end'], normal(ac['statement']))]
        if len(candidates) == 1:
            hc = candidates[0]
            matched.append((ac['id'], hc['id']))
            used_a.add(ac['id']); used_h.add(hc['id'])
    pairs = [(auto[a]['outcome'], truth[h]['outcome']) for a, h in matched if auto[a]['outcome'] in eligible and truth[h]['outcome'] in eligible]
    n = len(pairs)
    agreement = sum(a == b for a, b in pairs) / n if n else None
    pe = sum(sum(a == label for a, b in pairs) * sum(b == label for a, b in pairs) for label in eligible) / n**2 if n else None
    tp = sum(a != 'supported' and b != 'supported' for a, b in pairs)
    fp = sum(a != 'supported' and b == 'supported' for a, b in pairs)
    fn = sum(a == 'supported' and b != 'supported' for a, b in pairs)
    def extraction_key(c): return c['start'], c['end'], tuple(normal(c['statement']))
    found = {extraction_key(c) for c in automatic['claims']}
    expected = {extraction_key(c) for c in human['claims']}
    return {'paired_claims': n, 'excluded_or_unmatched': len(auto) + len(truth) - len(matched) - n,
            'raw_agreement': agreement, 'cohens_kappa': (agreement - pe) / (1 - pe) if pe is not None and pe < 1 else None,
            'error_precision': tp / (tp + fp) if tp + fp else None, 'error_recall': tp / (tp + fn) if tp + fn else None,
            'missed_errors': fn, 'incorrectly_flagged_errors': fp,
            'extraction_expected': len(expected), 'extraction_exact_matches': len(found & expected),
            'extraction_recall': len(found & expected) / len(expected) if expected else None,
            'extraction_method': 'Exact span and normalised statement alignment; semantic/split claim matching needs human adjudication.'}


class EvaluationRunner(Runner):
    prompt_path = PROMPT

    def __init__(self, engine):
        base = engine.runner
        super().__init__(engine.folder / 'provider-mock', engine.folder / 'provider-live', base.references, base.env, base.generator)
        self.engine = engine

    def ledger_path(self):
        return self.engine.runner.ledger_path()  # One cumulative paid-call reservation ledger.

    def dataset(self, ident, providers=()):
        source = self.engine.source(ident)
        if source['condition'] == 'real':
            original = self.engine.runner.dataset('reference-' + source['reference_version'], providers)
            if original['transcript_sha256'] != source['transcript_sha256']:
                raise ValueError('Report input differs from the frozen reviewed transcript.')
        payload = {k: source[k] for k in ['report', 'transcript', 'facts', 'cues']}
        return {'id': ident, 'meeting_id': source['meeting_id'], 'reference_version': source['reference_version'],
                'reference_sha256': source['reference_sha256'], 'condition': source['condition'],
                'transcript': json.dumps(payload, ensure_ascii=False), 'transcript_sha256': fingerprint(payload)}


class Engine:
    def __init__(self, runner=None, folder=None):
        self.runner = runner or Runner()
        self.folder = Path(folder or ROOT / 'data/local-admin/evaluations')
        self.execution = EvaluationRunner(self)

    def fixtures(self):
        return load(FIXTURE)

    def source(self, ident):
        fixture = self.fixtures()
        demo = next((r for r in fixture['reports'] if r['id'] == ident), None)
        if demo:
            return {'id': ident, 'condition': 'synthetic', 'meeting_id': 'synthetic-caption-fixture', 'report': demo['report'],
                    'transcript': fixture['transcript'], 'transcript_sha256': text_hash(fixture['transcript']),
                    'reference_version': fixture['version'], 'reference_sha256': fingerprint(fixture['facts']), 'facts': fixture['facts'], 'cues': fixture['cues']}
        if not re.fullmatch(r'(mock|live)-[a-f0-9]{32}', ident):
            raise ValueError('Select a saved report.')
        mode, run_id = ident.split('-', 1)
        run = load(self.runner.folder(mode) / 'reports' / (run_id + '.json'))
        if run['status'] != 'succeeded' or not run.get('report'):
            raise ValueError('Only completed reports can be evaluated.')
        transcript = run['exact_input']['transcript']
        if text_hash(transcript) != run['transcript_sha256']:
            raise ValueError('Generation transcript checksum mismatch.')
        if mode == 'mock':
            # Fixture facts cannot be attached to a different transcript.
            if transcript != fixture['transcript']:
                raise ValueError('This synthetic input has no associated evaluation reference fixture.')
            return {**self.source(fixture['reports'][0]['id']), 'id': ident, 'report': run['report']}
        frozen = load(self.runner.references.folder / 'frozen' / (run['reference_version'] + '.json'))
        if frozen['sha256'] != run['reference_sha256'] or frozen['input_sha256'] != text_hash(transcript):
            raise ValueError('Generation reference snapshot checksum mismatch.')
        self.runner.dataset('reference-' + run['reference_version'])
        cues = []
        for c in frozen.get('ingestion', {}).get('cues', []):
            text = c.get('text', '')
            if text and c.get('selected', True) and text in transcript and ('[' + timestamp(c['start_ms']) + ' --> ') in transcript:
                cues.append({'id': c['id'], 'timestamp': timestamp(c['start_ms']), 'text': text, 'speaker_verified': False})
        if not cues:
            raise ValueError('Reviewed timestamped cues are required for evidence validation.')
        return {'id': ident, 'condition': 'real', 'meeting_id': run['meeting_id'], 'report': run['report'], 'transcript': transcript,
                'transcript_sha256': text_hash(transcript), 'reference_version': run['reference_version'],
                'reference_sha256': frozen['sha256'], 'facts': frozen['facts'], 'cues': cues, 'recording_url': frozen['meeting'].get('recording_url', '')}

    def state(self):
        reports = [{'id': r['id'], 'label': r['label'], 'condition': 'synthetic'} for r in self.fixtures()['reports']]
        for mode in ('mock', 'live'):
            for r in self.runner.history(mode):
                if r['status'] == 'succeeded':
                    reports.append({'id': mode + '-' + r['id'], 'label': mode + ' saved report ' + r['id'], 'condition': r['condition']})
        return {'reports': reports, 'models': self.runner.state()['live_models'], 'evaluations': [self.view(load(p)) for p in sorted(self.folder.glob('*/*.json'))]}

    def path(self, ident):
        if not re.fullmatch(r'[a-f0-9]{32}', ident):
            raise ValueError('Invalid evaluation ID.')
        matches = list(self.folder.glob('*/' + ident + '.json'))
        if len(matches) != 1:
            raise ValueError('Evaluation not found.')
        return matches[0]

    def view(self, record):
        result = copy.deepcopy(record)
        if record['mode'] == 'manual' and not record['revealed']:
            result['automated'] = None
            result['checks'] = []
        if result.get('automated') and record.get('independent'):
            result['reliability'] = reliability(result['automated'], record['independent'])
            result['category_reliability'] = {cat: reliability({k: [v for v in result['automated'][k] if cat in v.get('categories', [])] if k != 'coverage' else [] for k in ('claims', 'assessments', 'coverage')}, {k: [v for v in record['independent'][k] if cat in v.get('categories', [])] if k != 'coverage' else [] for k in ('claims', 'assessments', 'coverage')}) for cat in CATEGORIES}
        auto = record.get('automated') if record['revealed'] else None
        human = record.get('human')
        automatic = {a['claim_id']: a for a in auto['assessments']} if auto else {}
        reviewed = {a['claim_id']: a for a in human['assessments']} if human else {}
        paired = automatic.keys() & reviewed.keys()
        corrected = sum(automatic[k] != reviewed[k] for k in paired)
        result['efficiency'] = {'reports': 1, 'reviewed_claims': len(reviewed), 'mode': record['mode'],
                                'automated_decisions_compared': len(paired), 'automated_decisions_corrected': corrected,
                                'correction_rate': corrected / len(paired) if paired else None,
                                'missed_claims_added': len(reviewed.keys() - automatic.keys()) if auto else None,
                                'automated_processing_ms': sum(r.get('response_time_ms') or 0 for r in record['evaluator_runs']),
                                'evaluator_api_calls': sum(r['execution_mode'] == 'live' for r in record['evaluator_runs']),
                                'mock_calls': sum(r['execution_mode'] == 'mock' for r in record['evaluator_runs'])}
        return result

    def start(self, request):
        if not request.reviewer.strip():
            raise ValueError('A human reviewer name is required.')
        source = self.source(request.report_id)
        ident = uuid.uuid4().hex
        record = {'id': ident, 'schema_version': 'evaluation-v1', 'revision': 0, 'created_at': now(), 'generation_run_id': source['id'],
                  'condition': source['condition'], 'public': False, 'source': source, 'report_sha256': text_hash(source['report']),
                  'transcript_sha256': source['transcript_sha256'], 'reference_sha256': source['reference_sha256'],
                  'reference_version': source['reference_version'], 'rubric_version': '0.1-provisional', 'prompt_version': 'evaluation-v1',
                  'mode': request.mode, 'revealed': request.mode == 'assisted', 'automated': None, 'human': None, 'independent': None,
                  'final': None, 'status': 'pending', 'checks': [], 'history': [], 'timing': {'active_seconds': 0, 'started_at': None},
                  'evaluator_runs': [], 'notes': '', 'reviewer': request.reviewer.strip()}
        write_json(self.folder / source['condition'] / (ident + '.json'), record)
        return self.view(record)

    def review(self, request):
        if not request.reviewer.strip():
            raise ValueError('A human reviewer name is required.')
        with LOCK:
            path = self.path(request.id)
            record = load(path)
            if request.expected_revision != record['revision']:
                raise Conflict('Evaluation changed. Reload before saving; your local edits have not been saved.')
            before = copy.deepcopy(record.get('human'))
            if request.decisions is not None:
                decisions = validate_decisions(request.decisions.model_dump(), record['source'])
                if record['human'] != decisions and not request.notes.strip():
                    raise ValueError('Explain substantive changes in reviewer notes.')
                record['human'] = decisions
                record['final'] = None
                record['status'] = 'reviewing'
            if request.action == 'approve':
                if not record.get('human') or not request.notes.strip():
                    raise ValueError('Explicit human decisions and review notes are required for approval.')
                record['final'] = copy.deepcopy(record['human'])
                record['status'] = 'approved_local_only'
                record['approved_by'], record['approved_at'] = request.reviewer.strip(), now()
            if request.action == 'reveal':
                if record['mode'] != 'manual' or record['revealed'] or not record['human'] or record['status'] != 'approved_local_only':
                    raise ValueError('Save and approve an independent manual assessment before revealing suggestions.')
                record['independent'] = copy.deepcopy(record['human'])
                record['revealed'] = True
            if request.action in {'start_timer', 'pause_timer', 'approve', 'reveal'}:
                from datetime import datetime
                timing = record['timing']
                if timing['started_at']:
                    timing['active_seconds'] += max(0, (datetime.fromisoformat(now()) - datetime.fromisoformat(timing['started_at'])).total_seconds())
                    timing['started_at'] = None
                if request.action == 'start_timer':
                    timing['started_at'] = now()
            record['revision'] += 1
            record['notes'] = request.notes
            record['history'].append({'at': now(), 'reviewer': request.reviewer.strip(), 'action': request.action, 'notes': request.notes, 'before': before, 'after': copy.deepcopy(record['human'])})
            write_json(path, record)
            return self.view(record)

    def plan(self, value):
        record = load(self.path(value['id']))
        if record['mode'] == 'manual' and not record['revealed']:
            raise ValueError('Finish the independent manual review before running or revealing automation.')
        request = PlanRequest(dataset_id=record['generation_run_id'], model_ids=[value['model_id']], repeats=1,
                              mode='mock' if record['condition'] == 'synthetic' else 'live')
        plan = self.execution.plan(request)
        plan['evaluation_id'] = record['id']
        write_json(self.execution.folder(request.mode) / 'plans' / (plan['id'] + '.json'), plan)
        return plan

    def execute(self, request):
        with LOCK:
            return self._execute(request)

    def _execute(self, request):
        plan = load(self.execution.folder(request.mode) / 'plans' / (request.plan_id + '.json'))
        record_path = self.path(plan['evaluation_id'])
        record = load(record_path)
        if record['automated'] is not None or record['evaluator_runs']:
            raise ValueError('Create a separate evaluation to rerun; original judgments are immutable.')
        if request.mode == 'mock':
            expected = next((r['mocked'] for r in self.fixtures()['reports'] if r['id'] == record['generation_run_id']), None)
            if expected is None and record['source']['report'] == mock_generate('openai', 'mock', '', '', 16).report:
                sentence = 'The fictional council considered an emergency business loan programme.'
                source = record['source']
                start = source['report'].index(sentence)
                cue = source['cues'][0]
                expected = {'claims': [{'id': 'c1', 'excerpt': sentence, 'start': start, 'end': start + len(sentence), 'statement': sentence, 'categories': ['decision'], 'entities': [], 'numbers': [], 'dates': [], 'quotations': []}],
                            'assessments': [{'claim_id': 'c1', 'outcome': 'supported', 'reference_ids': [], 'evidence': [{'excerpt': cue['text'], 'cue_id': cue['id'], 'timestamp': cue['timestamp']}], 'explanation': 'Hand-authored mocked mapping to the fictional agenda introduction.', 'categories': ['decision'], 'investigation_required': False}],
                            'coverage': [{'fact_id': f['id'], 'outcome': 'omitted', 'report_excerpt': '', 'explanation': 'The brief hand-authored storage demonstration omits this important fact.'} for f in source['facts'] if f.get('completeness') and f.get('input_supported') == 'yes']}
            if expected is None:
                raise ValueError('No hand-authored evaluator response for this report. Use a labelled evaluation fixture.')
            self.execution.generator = lambda *args, **kwargs: Generation(json.dumps(expected), 'mock-evaluator-v1', {}, {'kind': 'developer-authored-mocked-evaluation'})
        else:
            self.execution.generator = self.runner.generator
        response = self.execution.execute(request)
        with LOCK:
            record = load(record_path)  # Retain any review changes made while the synchronous provider ran.
            run = response['runs'][0]
            record['evaluator_runs'].append(run)
            try:
                if run['status'] != 'succeeded':
                    raise ValueError('Evaluator failed or returned an incomplete response. Inspect the saved provider status; no automatic retry.')
                record['automated'] = validate_decisions(json.loads(run['report']), record['source'])
                record['checks'] = deterministic(record['automated'], record['source'])
                record['status'] = 'proposed' if not record['final'] else record['status']
            except (ValueError, TypeError) as error:
                record['evaluation_error'] = 'Evaluator output rejected: ' + str(error)
            record['revision'] += 1
            record['history'].append({'at': now(), 'action': 'automated_evaluation', 'reviewer': request.operator, 'provider_run_id': run['id']})
            write_json(record_path, record)
            return self.view(record)
