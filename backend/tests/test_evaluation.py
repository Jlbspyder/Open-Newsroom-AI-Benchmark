import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.evaluation import Engine, Start, Review, validate_decisions, deterministic, reliability, numbers
from backend.app.runner import Runner, ExecuteRequest
from backend.app.annotations import Conflict
from backend.app.scoring import load, ROOT
from backend.app.providers import ProviderFailure


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.engine = Engine(Runner(folder / 'generation-mock', folder / 'generation-live', env={}), folder / 'evaluations')

    def start(self, report='accurate', mode='assisted'):
        return self.engine.start(Start(report_id='synthetic-eval-' + report, mode=mode, reviewer='Developer test reviewer'))

    def expected(self, report='accurate'):
        return copy.deepcopy(next(r['mocked'] for r in self.engine.fixtures()['reports'] if r['id'] == 'synthetic-eval-' + report))

    def automate(self, record):
        plan = self.engine.plan({'id': record['id'], 'model_id': 'mock-openai'})
        return self.engine.execute(ExecuteRequest(plan_id=plan['id'], operator='Test operator', authorize=True, confirmation='RUN MOCK'))

    def test_all_distinct_fixtures_validate_atomic_excerpts_and_outcomes(self):
        for name in ('accurate', 'errors', 'omissions'):
            source = self.start(name)['source']
            result = validate_decisions(self.expected(name), source)
            for c in result['claims']:
                self.assertEqual(source['report'][c['start']:c['end']], c['excerpt'])
            self.assertEqual(len(result['claims']), len(result['assessments']))
        accurate = self.expected()
        self.assertTrue(any(not a['reference_ids'] and a['outcome'] == 'supported' for a in accurate['assessments']))
        self.assertTrue(any(c['outcome'] == 'omitted' for c in self.expected('omissions')['coverage']))
        outcomes = {a['outcome'] for a in self.expected('omissions')['assessments']}
        self.assertTrue({'unsupported', 'uncertain', 'not_assessable', 'contradicted'} <= outcomes)

    def test_bad_structure_duplicate_claims_and_report_mutation_rejected(self):
        source = self.start()['source']
        for change in ('extra', 'span', 'duplicate', 'category', 'quotation'):
            data = self.expected()
            if change == 'extra': data['unexpected'] = True
            if change == 'span': data['claims'][0]['excerpt'] = 'Invented report text'
            if change == 'duplicate': data['claims'].append(data['claims'][0])
            if change == 'category': data['claims'][0]['categories'] = ['bias']
            if change == 'quotation': data['claims'][0]['quotations'] = ['not in report']
            with self.assertRaises(ValueError): validate_decisions(data, source)

    def test_fabricated_evidence_timestamps_reference_and_coverage_rejected(self):
        source = self.start()['source']
        for change in ('excerpt', 'timestamp', 'cue_id', 'reference', 'coverage'):
            data = self.expected()
            if change in ('excerpt', 'timestamp', 'cue_id'): data['assessments'][0]['evidence'][0][change] = 'invalid'
            if change == 'reference': data['assessments'][0]['reference_ids'] = ['nonexistent']
            if change == 'coverage': data['coverage'] = []
            with self.assertRaises(ValueError): validate_decisions(data, source)

    def test_checks_context_quotes_and_disagreements(self):
        self.assertEqual(numbers('$12,345 and 4.5 percent'), numbers('12,345 dollars and 4.5%'))
        data = self.expected('errors')
        data['assessments'][0]['outcome'] = 'supported'
        checks = deterministic(data, self.start('errors')['source'])
        self.assertTrue(checks[0]['checks'][0]['potential_disagreement'])
        self.assertEqual(checks[0]['checks'][0]['result'], 'review')
        quotes = deterministic(self.expected('omissions'), self.start('omissions')['source'])
        self.assertEqual(quotes[0]['checks'][0]['result'], 'review')
        self.assertIn('no identity inferred', quotes[0]['checks'][1]['detail'])

    def test_mock_execution_human_correction_and_refresh_preserve_original(self):
        record = self.automate(self.start('errors'))
        original = copy.deepcopy(record['automated'])
        changed = copy.deepcopy(original)
        changed['assessments'][0]['outcome'] = 'uncertain'
        record = self.engine.review(Review(id=record['id'], expected_revision=record['revision'], reviewer='Human', decisions=changed, notes='Duration needs another listening check.'))
        fresh = Engine(self.engine.runner, self.engine.folder).state()['evaluations'][0]
        self.assertEqual(fresh['automated'], original)
        self.assertEqual(fresh['human'], changed)
        self.assertIsNone(fresh['final'])
        self.assertEqual(fresh['history'][-1]['after'], changed)
        self.assertEqual(fresh['efficiency']['automated_decisions_corrected'], 1)
        self.assertEqual(fresh['efficiency']['evaluator_api_calls'], 0)
        self.assertEqual(fresh['evaluator_runs'][0]['cost_basis'], 'mock-no-charge')
        self.assertNotIn('requested_model', json.loads(fresh['evaluator_runs'][0]['exact_input']['transcript']))
        with self.assertRaises(ValueError): self.automate(record)

    def test_manual_independent_judgments_before_reveal(self):
        record = self.start(mode='manual')
        self.assertIsNone(record['automated'])
        with self.assertRaises(ValueError): self.automate(record)
        with self.assertRaises(ValueError): self.engine.review(Review(id=record['id'], expected_revision=0, reviewer='Human', action='reveal'))
        record = self.engine.review(Review(id=record['id'], expected_revision=0, reviewer='Human', decisions=self.expected(), notes='Independent manual inspection.', action='approve'))
        record = self.engine.review(Review(id=record['id'], expected_revision=1, reviewer='Human', action='reveal'))
        record = self.automate(record)
        self.assertEqual(record['independent'], self.expected())
        self.assertEqual(record['reliability']['raw_agreement'], 1)
        self.assertIsNone(record['reliability']['cohens_kappa'])  # only one outcome class
        with self.assertRaises(ValueError): self.engine.review(Review(id=record['id'], expected_revision=record['revision'], reviewer='Human', action='reveal'))

    def test_zero_uncertain_excluded_and_error_metrics(self):
        empty = {'claims': [], 'assessments': [], 'coverage': []}
        self.assertIsNone(reliability(empty, empty)['raw_agreement'])
        a = self.expected('errors'); h = copy.deepcopy(a)
        h['assessments'][0]['outcome'] = 'supported'  # false positive
        a['assessments'][1]['outcome'] = 'supported'  # missed error
        a['assessments'][2]['outcome'] = 'uncertain'
        metrics = reliability(a, h)
        self.assertEqual(metrics['missed_errors'], 1)
        self.assertEqual(metrics['incorrectly_flagged_errors'], 1)
        self.assertEqual(metrics['paired_claims'], 5)
        self.assertEqual(metrics['excluded_or_unmatched'], 1)
        self.assertAlmostEqual(metrics['raw_agreement'], .6)

    def test_revision_reason_timer_and_isolation(self):
        record = self.start()
        with self.assertRaises(ValueError): self.engine.review(Review(id=record['id'], expected_revision=0, reviewer='Human', decisions=self.expected()))
        with patch('backend.app.evaluation.now', return_value='2026-12-03T10:00:00+00:00'):
            record = self.engine.review(Review(id=record['id'], expected_revision=0, reviewer='Human', action='start_timer'))
        with patch('backend.app.evaluation.now', return_value='2026-12-03T10:00:12+00:00'):
            record = self.engine.review(Review(id=record['id'], expected_revision=1, reviewer='Human', action='pause_timer'))
        self.assertEqual(record['timing']['active_seconds'], 12)
        self.assertIsNone(record['timing']['started_at'])
        with self.assertRaises(Conflict): self.engine.review(Review(id=record['id'], expected_revision=0, reviewer='Human'))
        self.assertTrue((self.engine.folder / 'synthetic' / (record['id'] + '.json')).exists())
        self.assertFalse((self.engine.folder / 'real').exists())
        self.assertFalse(record['public'])

    def test_malformed_provider_response_retained_and_rejected(self):
        record = self.start()
        expected = self.engine.fixtures()
        expected['reports'][0]['mocked'] = {'claims': 'malformed'}
        with patch.object(self.engine, 'fixtures', return_value=expected):
            result = self.automate(record)
        self.assertIsNone(result['automated'])
        self.assertIn('rejected', result['evaluation_error'])
        self.assertEqual(len(result['evaluator_runs']), 1)

    def test_calls_input_and_authorization_limits(self):
        record = self.start()
        self.engine.runner.env['ONAB_MAX_INPUT_BYTES'] = '100'
        with self.assertRaises(ValueError): self.automate(record)
        self.engine.runner.env.clear()
        plan = self.engine.plan({'id': record['id'], 'model_id': 'mock-openai'})
        with self.assertRaises(ValueError): self.engine.execute(ExecuteRequest(plan_id=plan['id'], operator='Human', confirmation='RUN MOCK'))
        self.assertEqual(len(self.engine.state()['evaluations'][0]['evaluator_runs']), 0)
        self.assertEqual(self.engine.execution.ledger_path(), self.engine.runner.ledger_path())

    def test_real_source_not_invented_or_retrieved(self):
        with self.assertRaises(ValueError): self.engine.source('longbeach-20200414-20-0310')
        with self.assertRaises(ValueError): self.engine.execution.dataset('reference-v0001', ['openai'])

    def test_reserved_synthetic_cases_and_extraction_completeness(self):
        reserve = load(ROOT / 'data/fixtures/evaluation-validation.json')
        for case in reserve['cases']:
            report = case['report']
            if case['id'] == 'missed-extraction': report_claim = 'The motion passed.'
            else: report_claim = report
            claim = {'id': 'a1', 'excerpt': report_claim, 'start': 0, 'end': len(report_claim), 'statement': report_claim,
                     'categories': [case['category']], 'entities': [], 'numbers': [], 'dates': [], 'quotations': []}
            source = {'report': report, 'transcript': case['source'], 'facts': [], 'cues': [{'id': 'test-cue', 'text': case['source'], 'timestamp': '00:01:00.000'}]}
            data = {'claims': [claim], 'assessments': [{'claim_id': 'a1', 'outcome': case['outcome'], 'reference_ids': [],
                    'evidence': [{'excerpt': case['source'], 'cue_id': 'test-cue', 'timestamp': '00:01:00.000'}] if case['outcome'] in ('supported', 'contradicted') else [],
                    'explanation': 'Developer expected outcome, not an LLM result.', 'categories': [case['category']], 'investigation_required': True}], 'coverage': []}
            validate_decisions(data, source)
            if case['id'] == 'missed-extraction':
                human = copy.deepcopy(data)
                sentence = 'Applications close in May.'
                human['claims'].append({**claim, 'id': 'h2', 'excerpt': sentence, 'statement': sentence, 'start': report.index(sentence), 'end': len(report)})
                human['assessments'].append({**human['assessments'][0], 'claim_id': 'h2'})
                self.assertEqual(reliability(data, human)['extraction_recall'], .5)
        self.assertEqual(len(reserve['cases']), 17)

    def test_independent_ids_can_align_without_exposing_suggestions(self):
        automatic = self.expected('errors')
        human = copy.deepcopy(automatic)
        for i, claim in enumerate(human['claims']):
            claim['id'] = 'manual-' + str(i)
            human['assessments'][i]['claim_id'] = claim['id']
        self.assertEqual(reliability(automatic, human)['raw_agreement'], 1)
        self.assertEqual(reliability(automatic, human)['paired_claims'], len(human['claims']))

    def test_provider_failure_preserves_record_no_automatic_retry(self):
        record = self.start()
        plan = self.engine.plan({'id': record['id'], 'model_id': 'mock-openai'})
        with patch('backend.app.evaluation.Generation', side_effect=ProviderFailure('test_failure', 'Mock failure; no network.')):
            result = self.engine.execute(ExecuteRequest(plan_id=plan['id'], operator='Human', authorize=True, confirmation='RUN MOCK'))
        self.assertIsNone(result['automated'])
        self.assertEqual(result['evaluator_runs'][0]['status'], 'failed')
        self.assertIn('rejected', result['evaluation_error'])

    def test_saved_generation_report_uses_associated_fixture(self):
        from backend.app.runner import PlanRequest
        plan = self.engine.runner.plan(PlanRequest(dataset_id='synthetic-caption-fixture-v1', model_ids=['mock-openai']))
        run = self.engine.runner.execute(ExecuteRequest(plan_id=plan['id'], operator='Human', authorize=True, confirmation='RUN MOCK'))['runs'][0]
        record = self.engine.start(Start(report_id='mock-' + run['id'], mode='assisted', reviewer='Human'))
        result = self.automate(record)
        self.assertEqual(result['source']['report'], run['report'])
        self.assertIsNotNone(result['automated'])


if __name__ == '__main__':
    unittest.main()
