import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.app.annotations import Store, Freeze, fingerprint
from backend.app.providers import Generation, ProviderFailure, live_generate, mock_generate
from backend.app.runner import Runner, PlanRequest, ExecuteRequest


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.references = Store(self.folder / 'annotations')
        self.env = {}
        self.runner = Runner(self.folder / 'mock', self.folder / 'real', self.references, self.env)

    def tearDown(self):
        self.temp.cleanup()

    def plan(self, **changes):
        values = dict(dataset_id='synthetic-caption-fixture-v1', model_ids=['mock-openai', 'mock-anthropic', 'mock-gemini'], repeats=1, mode='mock')
        values.update(changes)
        return self.runner.plan(PlanRequest(**values))

    def execute(self, plan, **changes):
        values = dict(plan_id=plan['id'], mode=plan['mode'], operator='Synthetic test operator', authorize=True,
                      confirmation='RUN MOCK' if plan['mode'] == 'mock' else 'AUTHORIZE PAID CALLS')
        values.update(changes)
        return self.runner.execute(ExecuteRequest(**values))

    def real_fixture(self):
        doc = self.references.read()
        text = 'Fictional reviewed input for an isolated runner test.'
        doc['meeting']['id'] = 'test-only-council'
        doc['source'].update(rights_status='cleared', rights_notes='Synthetic test permission only; never actual clearance.',
            rights_evidence_url='https://example.org/test-only', transcript_original=text, transcript_reviewed=text,
            transcript_status='reviewed', boundary_notes='Test boundary', correction_notes='Test input, no changes',
            external_processing=True, external_providers=['openai', 'anthropic', 'gemini'], external_usage_notes='Test provider clearance only.')
        fact = doc['facts'][0]
        fact.update(statement='NEVER_SEND_REFERENCE_ANSWER_SENTINEL', transcript_excerpt=text, input_supported='yes',
                    status='approved', reviewer='Synthetic test reviewer', reviewed_at=datetime.now(timezone.utc).isoformat())
        doc['facts'] = [fact]
        self.references.persist(doc)
        self.references.freeze(Freeze(expected_revision=0, reviewer='Synthetic test reviewer', notes='Synthetic test freeze only'))
        return 'reference-v0001'

    def live_config(self):
        models = [{'id': p, 'provider': p, 'model': f'test-{p}', 'input_usd_per_million': 1.0, 'output_usd_per_million': 2.0,
                   'pricing_url': 'https://example.org/synthetic-pricing', 'pricing_checked_at': datetime.now(timezone.utc).strftime('%Y-%m-%d')}
                  for p in ['openai', 'anthropic', 'gemini']]
        path = self.folder / 'models.json'
        path.write_text(json.dumps(models), encoding='utf-8')
        self.env.update(ONAB_MODEL_CONFIG=str(path), ONAB_LIVE_ENABLED='true', ONAB_LIVE_BUDGET_USD='2',
                        OPENAI_API_KEY='private-openai-test-key', ANTHROPIC_API_KEY='private-anthropic-test-key', GEMINI_API_KEY='private-gemini-test-key')
        return models, path

    def test_complete_mock_batch_persistence_unique_runs_and_exact_inputs(self):
        seen = []
        def generate(*args, **kwargs):
            seen.append((args, kwargs))
            result = mock_generate(*args, **kwargs)
            result.report = '  Original output\nwith exact whitespace.  '
            return result
        self.runner.generator = generate
        plan = self.plan(repeats=2)
        result = self.execute(plan)
        self.assertEqual(len(result['runs']), 6)
        self.assertEqual(len({r['id'] for r in result['runs']}), 6)
        self.assertEqual(len({(args[2], args[3]) for args, kwargs in seen}), 1)
        self.assertTrue(all(kwargs['key'] is None for args, kwargs in seen))
        self.assertTrue(all(r['condition'] == 'synthetic' and r['kind'] == 'mock-generation' and not r['public'] for r in result['runs']))
        self.assertTrue(all(r['report'] == '  Original output\nwith exact whitespace.  ' for r in result['runs']))
        reloaded = Runner(self.folder / 'mock', self.folder / 'real', self.references, self.env)
        self.assertEqual(len(reloaded.history('mock')), 6)
        self.assertEqual(reloaded.history('live'), [])
        self.execute(self.plan(model_ids=['mock-openai']))
        self.assertEqual(len(self.runner.history('mock')), 7)

    def test_failed_provider_does_not_destroy_successful_siblings(self):
        def generate(provider, *args, **kwargs):
            if provider == 'anthropic':
                raise ProviderFailure('rate_limit', 'Synthetic test failure; no network.')
            return mock_generate(provider, *args, **kwargs)
        self.runner.generator = generate
        runs = self.execute(self.plan())['runs']
        self.assertEqual([r['status'] for r in runs], ['succeeded', 'failed', 'succeeded'])
        self.assertEqual(len(self.runner.history('mock')), 3)

    def test_authorization_and_single_use_plan(self):
        plan = self.plan()
        with self.assertRaisesRegex(ValueError, 'authorization'):
            self.execute(plan, authorize=False)
        with self.assertRaisesRegex(ValueError, 'authorization'):
            self.execute(plan, confirmation='wrong')
        self.execute(plan)
        with self.assertRaisesRegex(ValueError, 'consumed'):
            self.execute(plan)

    def test_limits_and_no_truncation(self):
        with self.assertRaisesRegex(ValueError, 'MAX_API_CALLS'):
            self.plan(repeats=3)
        self.env['ONAB_MAX_INPUT_BYTES'] = '100'
        with self.assertRaisesRegex(ValueError, 'no transcript was truncated'):
            self.plan()
        self.env['ONAB_MAX_OUTPUT_TOKENS'] = '0'
        with self.assertRaisesRegex(ValueError, 'limits'):
            self.plan()

    def test_disabled_live_missing_freeze_and_condition_isolation(self):
        self.assertFalse(self.runner.state()['live_enabled'])
        with self.assertRaises(ValueError):
            self.plan(mode='live', model_ids=['openai'], dataset_id='reference-v0001')
        with self.assertRaisesRegex(ValueError, 'frozen'):
            self.runner.dataset('reference-v0001')
        dataset = self.real_fixture()
        with self.assertRaisesRegex(ValueError, 'Mocked responses'):
            self.plan(dataset_id=dataset)
        self.live_config()
        with self.assertRaisesRegex(ValueError, 'Mocked responses'):
            self.plan(mode='live', model_ids=['openai'])
        self.env['ONAB_LIVE_ENABLED'] = 'false'
        with self.assertRaisesRegex(ValueError, 'disabled'):
            self.plan(mode='live', model_ids=['openai'], dataset_id=dataset)

    def test_real_clearance_checks_and_reference_answers_never_sent(self):
        dataset = self.real_fixture()
        self.live_config()
        seen = []
        def generate(*args, **kwargs):
            seen.append(args)
            return Generation('Unmodified fictional test output', args[1], {'input_tokens': 20, 'output_tokens': 10}, {'text': 'Test response'})
        self.runner.generator = generate
        with patch('backend.app.runner.sdk_available', return_value=True):
            plan = self.plan(mode='live', model_ids=['openai', 'anthropic', 'gemini'], dataset_id=dataset)
            self.assertNotIn('NEVER_SEND_REFERENCE_ANSWER_SENTINEL', json.dumps(plan))
            runs = self.execute(plan)['runs']
        self.assertEqual(len({(args[2], args[3]) for args in seen}), 1)
        self.assertTrue(all(r['condition'] == 'real' and r['approval_status'] == 'not_evaluated' for r in runs))
        self.assertNotIn('NEVER_SEND_REFERENCE_ANSWER_SENTINEL', json.dumps(seen))
        for key in self.runner.secrets():
            self.assertNotIn(key, json.dumps(runs))
            self.assertNotIn(key, json.dumps(self.runner.state()))

    def test_frozen_input_and_current_provider_permissions_required(self):
        dataset = self.real_fixture()
        path = self.references.folder / 'frozen/v0001.json'
        original = json.loads(path.read_text())
        for change in ['transcript', 'review', 'external', 'approval']:
            frozen = copy.deepcopy(original)
            if change == 'transcript': frozen['source']['transcript_reviewed'] = 'Tampered'
            if change == 'review': frozen['source']['transcript_status'] = 'pending'
            if change == 'external': frozen['source']['external_processing'] = False
            if change == 'approval': frozen['facts'][0]['status'] = 'pending'
            if change != 'transcript':
                frozen.pop('sha256')
                frozen['sha256'] = fingerprint(frozen)
            path.write_text(json.dumps(frozen))
            with self.assertRaises(ValueError): self.runner.dataset(dataset, ['openai'])
        path.write_text(json.dumps(original))
        doc = self.references.read()
        doc['source']['external_providers'] = ['openai']
        self.references.persist(doc)
        with self.assertRaisesRegex(ValueError, 'every selected'):
            self.runner.dataset(dataset, ['gemini'])

    def test_configuration_keys_prices_budget_and_stale_plans(self):
        dataset = self.real_fixture()
        models, path = self.live_config()
        args = dict(mode='live', model_ids=['openai'], dataset_id=dataset)
        with patch('backend.app.runner.sdk_available', return_value=True):
            self.env.pop('OPENAI_API_KEY')
            with self.assertRaisesRegex(ValueError, 'API key'): self.plan(**args)
            self.env['OPENAI_API_KEY'] = 'private-openai-test-key'
            models[0]['input_usd_per_million'] = None
            path.write_text(json.dumps(models))
            with self.assertRaisesRegex(ValueError, 'pricing'): self.plan(**args)
            models[0]['input_usd_per_million'] = 1.0
            path.write_text(json.dumps(models))
            self.env['ONAB_LIVE_BUDGET_USD'] = '0.000001'
            with self.assertRaisesRegex(ValueError, 'spending'): self.plan(**args)
            self.env['ONAB_LIVE_BUDGET_USD'] = '2'
            plan = self.plan(**args)
            self.env['ONAB_MAX_OUTPUT_TOKENS'] = '1000'
            with self.assertRaisesRegex(ValueError, 'changed after preview'): self.execute(plan)

    def test_cumulative_budget_reserves_failed_requests(self):
        dataset = self.real_fixture()
        self.live_config()
        self.runner.generator = lambda *a, **k: (_ for _ in ()).throw(ProviderFailure('timeout', 'Synthetic timeout'))
        with patch('backend.app.runner.sdk_available', return_value=True):
            plan = self.plan(mode='live', model_ids=['openai'], dataset_id=dataset)
            self.env['ONAB_LIVE_BUDGET_USD'] = plan['estimated_max_cost_usd']
            plan = self.plan(mode='live', model_ids=['openai'], dataset_id=dataset)
            self.execute(plan)
            self.assertEqual(self.runner.reserved(), plan['estimated_max_cost_usd'])
            with self.assertRaisesRegex(ValueError, 'spending'):
                self.plan(mode='live', model_ids=['openai'], dataset_id=dataset)

    def test_secret_bearing_provider_output_is_not_saved_or_rewritten(self):
        self.env['OPENAI_API_KEY'] = 'private-openai-test-key'
        self.runner.generator = lambda *a, **k: Generation(self.env['OPENAI_API_KEY'], 'mock', {}, {})
        result = self.execute(self.plan(model_ids=['mock-openai']))['runs'][0]
        self.assertEqual(result['status'], 'failed')
        self.assertIsNone(result['report'])
        self.assertNotIn(self.env['OPENAI_API_KEY'], json.dumps(self.runner.history('mock')))

    def test_plan_tampering_and_duplicate_model_rejected(self):
        with self.assertRaisesRegex(ValueError, 'only once'):
            self.plan(model_ids=['mock-openai', 'mock-openai'])
        plan = self.plan()
        path = self.runner.mock_folder / 'plans' / (plan['id'] + '.json')
        value = json.loads(path.read_text())
        value['dataset']['transcript'] = 'Changed after preview'
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'integrity'):
            self.execute(plan)


class ProviderAdapterTests(unittest.TestCase):
    def test_adapter_payloads_and_no_retries_without_network(self):
        calls = {}
        def response(data, text=None):
            return SimpleNamespace(model_dump=lambda **_: data, output_text=text)
        class Client:
            def __init__(self, **options):
                calls['options'] = options
                self.responses = self.messages = SimpleNamespace(create=self.create)
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def create(self, **body):
                calls['body'] = body
                return calls['response']
        for provider, module, constructor in [('openai', 'openai', 'OpenAI'), ('anthropic', 'anthropic', 'Anthropic')]:
            calls['response'] = response({'model': 'returned-id', 'status': 'completed', 'stop_reason': 'end_turn',
                'content': [{'type': 'text', 'text': ' Original output '}], 'usage': {'input_tokens': 2, 'output_tokens': 3}}, ' Original output ')
            with patch.dict('sys.modules', {module: SimpleNamespace(**{constructor: Client})}):
                result = live_generate(provider, 'requested-id', 'same instructions', 'same transcript', 123, 'backend-only-key', timeout=5)
            self.assertEqual(result.report, ' Original output ')
            self.assertEqual(calls['options']['max_retries'], 0)
            self.assertEqual(calls['options']['timeout'], 5)
            self.assertNotIn('temperature', calls['body'])
            self.assertNotIn('backend-only-key', json.dumps(calls['body']))
            if provider == 'openai':
                self.assertEqual(calls['body']['input'][0]['content'][0]['text'], 'same transcript')
                self.assertFalse(calls['body']['store'])
                self.assertEqual(calls['body']['truncation'], 'disabled')
            else:
                self.assertEqual(calls['body']['messages'][0]['content'], 'same transcript')

    def test_provider_errors_do_not_expose_exception_secrets(self):
        class BadClient:
            def __init__(self, **kwargs): raise RuntimeError('private-secret-do-not-log')
        with patch.dict('sys.modules', {'openai': SimpleNamespace(OpenAI=BadClient)}):
            with self.assertRaises(ProviderFailure) as context:
                live_generate('openai', 'test', 'instructions', 'transcript', 100, 'private-secret-do-not-log')
        self.assertNotIn('private-secret', str(context.exception))

    def test_gemini_payload_no_retry_and_original_response(self):
        calls = {}
        raw = {'model_version': 'returned-gemini', 'usage_metadata': {'prompt_token_count': 3, 'candidates_token_count': 5, 'thoughts_token_count': 2},
               'candidates': [{'finish_reason': 'STOP', 'content': {'parts': [{'text': 'Private thought', 'thought': True}, {'text': ' Exact report ', 'thought': False}]}}]}
        def options(**kwargs):
            return SimpleNamespace(**kwargs)
        def generate(**kwargs):
            calls['payload'] = kwargs
            return SimpleNamespace(model_dump=lambda **_: raw)
        class Client:
            def __init__(self, **kwargs):
                calls['client'] = kwargs
                self.models = SimpleNamespace(generate_content=generate)
            def __enter__(self): return self
            def __exit__(self, *args): pass
        types = SimpleNamespace(HttpOptions=options, HttpRetryOptions=options, Content=options, Part=options, GenerateContentConfig=options)
        genai = SimpleNamespace(Client=Client, types=types)
        with patch.dict('sys.modules', {'google': SimpleNamespace(genai=genai), 'google.genai': genai}):
            result = live_generate('gemini', 'requested-gemini', 'same instructions', 'same transcript', 100, 'private-test-key', timeout=4)
        self.assertEqual(calls['client']['http_options'].retry_options.attempts, 1)
        self.assertEqual(calls['client']['http_options'].timeout, 4000)
        self.assertEqual(calls['payload']['contents'].parts[0].text, 'same transcript')
        self.assertEqual(calls['payload']['config'].system_instruction, 'same instructions')
        self.assertEqual(result.report, ' Exact report ')
        self.assertEqual(result.raw_response, raw)
        self.assertEqual(result.usage['reasoning_tokens'], 2)
