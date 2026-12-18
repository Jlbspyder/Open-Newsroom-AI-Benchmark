import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.annotations import Store, FactEdit, Freeze, SourceEdit, SEED
from backend.app.captions import (CaptionWorkflow, Ingest, ResolveFlag, FIXTURE, SYNTHETIC_SEED,
                                  clean_text, parse_vtt, validate_review)


class CaptionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.store = Store(self.folder, SYNTHETIC_SEED)
        self.workflow = CaptionWorkflow(self.store, synthetic=True)

    def tearDown(self):
        self.temp.cleanup()

    def ingest(self, **changes):
        return self.workflow.ingest(Ingest(expected_revision=self.store.read()['revision'], reviewer='Synthetic test operator', **changes))

    def resolve(self, flag='loan-terms', decision='confirmed', changes=None):
        return self.workflow.resolve(ResolveFlag(expected_revision=self.store.read()['revision'], reviewer='Synthetic test listener',
                                                flag_id=flag, decision=decision, notes='Synthetic listening simulation only.', changes=changes or []))

    def test_formatting_preserves_meaning_and_uncertainty(self):
        original = '<v Test Speaker><b>Not</b> $12,345 &amp; 4.5%\n [inaudible] >> unknown</v>'
        self.assertEqual(clean_text(original), 'Test Speaker: Not $12,345 & 4.5% [inaudible] >> unknown')
        self.assertEqual(clean_text('and last loans'), 'and last loans')
        self.assertEqual(clean_text('able to obtain other loans'), 'able to obtain other loans')

    def test_raw_bytes_timestamps_and_final_decision_preserved(self):
        doc = self.ingest()
        ingestion = doc['ingestion']
        path = self.folder / ingestion['raw_file']
        self.assertEqual(path.read_bytes(), FIXTURE.read_bytes())
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), ingestion['raw_sha256'])
        source = doc['source']
        self.assertIn('fictional motion carries', source['transcript_reviewed'])
        self.assertNotIn('unrelated synthetic motion', source['transcript_reviewed'])
        self.assertNotIn('unrelated fictional leases', source['transcript_reviewed'])
        self.assertIn('01:12:29.575 --> 01:12:31.575', source['transcript_original'])
        self.assertIn('<b>no fees</b>', source['transcript_original'])
        self.assertNotIn('<b>', source['transcript_reviewed'])
        self.assertEqual(source['transcript_status'], 'pending')
        self.assertIsNone(source['reviewer'])
        self.assertTrue(all(f['status'] == 'pending' and f['input_supported'] == 'unknown' for f in doc['facts']))

    def test_fifteen_proposals_are_exact_unverified_input_excerpts(self):
        doc = self.ingest()
        self.assertEqual(len(doc['ingestion']['suggestions']), 15)
        for suggestion, fact in zip(doc['ingestion']['suggestions'], doc['facts']):
            self.assertEqual(suggestion['status'], 'proposed')
            self.assertIn(suggestion['excerpt'], doc['source']['transcript_reviewed'])
            self.assertEqual(fact['transcript_excerpt'], suggestion['excerpt'])
            self.assertIn('not a semantic', suggestion['method'])

    def test_real_import_blocked_before_any_network_or_file_access(self):
        real = Store(self.folder / 'real', SEED)
        with patch('backend.app.captions.fetch_official') as fetch:
            with self.assertRaisesRegex(ValueError, 'usage clearance'):
                CaptionWorkflow(real).ingest(Ingest(expected_revision=0, reviewer='Test'))
            fetch.assert_not_called()
        self.assertFalse((real.folder / 'workspace.json').exists())
        self.assertFalse((real.folder / 'captions').exists())

    def test_cleared_real_path_uses_mocked_transport_and_stays_pending(self):
        real = Store(self.folder / 'real', SEED)
        doc = real.read()
        source = {k: v for k, v in doc['source'].items() if k not in {'reviewer', 'reviewed_at'}}
        source.update(rights_status='cleared', rights_notes='Synthetic test permission; not a real clearance.', rights_evidence_url='https://example.org/test')
        real.source(SourceEdit(expected_revision=0, reviewer='Test', source=source))
        with patch('backend.app.captions.fetch_official', return_value=FIXTURE.read_bytes()) as fetch:
            result = CaptionWorkflow(real).ingest(Ingest(expected_revision=1, reviewer='Test'))
            fetch.assert_called_once()
        self.assertEqual(result['source']['transcript_status'], 'pending')
        self.assertEqual(result['freezes'], [])

    def test_synthetic_mode_cannot_target_real_store_or_freeze(self):
        with self.assertRaisesRegex(ValueError, 'remain separate'):
            CaptionWorkflow(Store(self.folder / 'real'), synthetic=True).ingest(Ingest(expected_revision=0, reviewer='Test'))
        doc = self.ingest()
        with self.assertRaisesRegex(ValueError, 'Synthetic caption'):
            self.store.freeze(Freeze(expected_revision=doc['revision'], reviewer='Test', notes='Test'))

    def test_explicit_correction_preserves_original_and_audit(self):
        doc = self.ingest()
        original = doc['source']['transcript_original']
        cue = next(c for c in doc['ingestion']['cues'] if 'and last loans' in c['text'])
        before = cue['text']
        replacement = '>> Test correction: $12,345 or less; synthetic listening simulation.'
        changed = self.resolve(decision='corrected', changes=[dict(cue_id=cue['id'], text=replacement)])
        self.assertEqual(changed['source']['transcript_original'], original)
        self.assertIn(replacement, changed['source']['transcript_reviewed'])
        self.assertNotIn(before, changed['source']['transcript_reviewed'])
        log = changed['ingestion']['corrections'][-1]
        self.assertEqual((log['before'], log['after']), (before, replacement))
        self.assertEqual(log['reviewer'], 'Synthetic test listener')
        fact = changed['facts'][2]
        self.assertIn(replacement, fact['transcript_excerpt'])
        self.assertEqual(fact['input_supported'], 'unknown')
        self.assertEqual(fact['status'], 'pending')
        self.assertEqual(changed['source']['transcript_status'], 'pending')

    def test_confirm_and_uncertain_do_not_invent_corrections(self):
        before = self.ingest()['source']['transcript_reviewed']
        self.resolve()
        doc = self.resolve(flag='eligibility', decision='uncertain')
        self.assertEqual(doc['source']['transcript_reviewed'], before)
        self.assertEqual(doc['ingestion']['corrections'], [])
        self.assertEqual(doc['source']['transcript_status'], 'pending')

    def test_bounds_reextract_preserves_corrections_and_never_refetches(self):
        doc = self.ingest()
        cue = next(c for c in doc['ingestion']['cues'] if 'and last loans' in c['text'])
        self.resolve(decision='corrected', changes=[dict(cue_id=cue['id'], text='>> Explicit synthetic correction.')])
        with patch('backend.app.captions.fetch_official') as fetch:
            result = self.ingest(start='01:05:18.000', end='01:12:36.000')
            fetch.assert_not_called()
        self.assertIn('Explicit synthetic correction.', result['source']['transcript_reviewed'])
        self.assertTrue(all(f['decision'] == 'pending' for f in result['ingestion']['flags']))

    def test_missing_outcome_and_invalid_timings_flagged(self):
        doc = self.ingest(end='01:12:26.000')
        self.assertTrue(any(f['id'] == 'missing-outcome' for f in doc['ingestion']['flags']))
        raw = b'WEBVTT\n\n01:06:25.000 --> 01:06:24.000\nBad timing, untouched.\n\n01:06:24.000 --> 01:06:27.000\nOverlap.\n'
        with patch.object(Path, 'read_bytes', return_value=raw):
            doc = CaptionWorkflow(Store(self.folder / 'timing', SYNTHETIC_SEED), synthetic=True).ingest(Ingest(expected_revision=0, reviewer='Test'))
        self.assertTrue(any(f['kind'] == 'timing' for f in doc['ingestion']['flags']))
        self.assertIn('01:06:25.000 --> 01:06:24.000', doc['source']['transcript_original'])

    def test_manual_evidence_not_overwritten_and_no_match_not_fabricated(self):
        doc = self.ingest()
        fact = {k: v for k, v in doc['facts'][0].items() if k not in {'reviewer', 'reviewed_at'}}
        fact.update(transcript_excerpt='Manually supplied evidence remains untouched.')
        self.store.fact(FactEdit(expected_revision=doc['revision'], reviewer='Test', action='save', fact=fact))
        self.resolve()
        self.assertEqual(self.store.read()['facts'][0]['transcript_excerpt'], fact['transcript_excerpt'])
        result = self.ingest(start='01:12:33.000', end='01:12:36.000')
        self.assertTrue(any(s['status'] == 'no_match' and not s['excerpt'] for s in result['ingestion']['suggestions']))

    def test_checklist_gates_and_original_integrity(self):
        doc = self.ingest()
        with self.assertRaisesRegex(ValueError, 'listening checklist'):
            validate_review(doc)
        source = {k: v for k, v in doc['source'].items() if k not in {'reviewer', 'reviewed_at'}}
        source['transcript_original'] = 'Overwritten original'
        with self.assertRaisesRegex(ValueError, 'Original captions cannot be edited'):
            self.store.source(SourceEdit(expected_revision=doc['revision'], reviewer='Test', source=source))
        for flag in doc['ingestion']['flags']:
            self.resolve(flag=flag['id'])
        result = self.store.read()
        validate_review(result)
        self.assertEqual(result['source']['transcript_status'], 'pending')
        self.assertTrue(all(f['status'] == 'pending' for f in result['facts']))

    def test_bad_files_and_empty_ranges_fail_without_partial_workspace(self):
        for raw in [b'<html>not captions</html>', b'WEBVTT\n\n01:99:00.000 --> 01:06:00.000\nInvalid\n', b'WEBVTT\n\nBroken block\n']:
            with self.assertRaises(ValueError):
                parse_vtt(raw)
        for bounds in [dict(start='bad'), dict(start='01:13:00.000', end='01:12:00.000'), dict(start='02:00:00.000', end='02:01:00.000')]:
            with self.assertRaises(ValueError):
                self.ingest(**bounds)
        self.assertFalse((self.folder / 'workspace.json').exists())

    def test_checklist_rejects_invented_cue_ids_and_implicit_corrections(self):
        self.ingest()
        with self.assertRaisesRegex(ValueError, 'distinct cues'):
            self.resolve(decision='corrected', changes=[dict(cue_id='cue-fake', text='Invented')])
        with self.assertRaisesRegex(ValueError, 'actual correction'):
            self.resolve(decision='corrected')
        with self.assertRaisesRegex(ValueError, 'corrected decision'):
            self.resolve(changes=[dict(cue_id='cue-00005', text='Changed')])

    def test_full_human_review_is_explicit_and_later_corrections_invalidate_it(self):
        doc = self.ingest()
        source = {k: v for k, v in doc['source'].items() if k not in {'reviewer', 'reviewed_at'}}
        source['transcript_status'] = 'reviewed'
        with self.assertRaisesRegex(ValueError, 'listening checklist'):
            self.store.source(SourceEdit(expected_revision=doc['revision'], reviewer='Test listener', source=source))
        for flag in doc['ingestion']['flags']:
            self.resolve(flag=flag['id'])
        doc = self.store.read()
        source = {k: v for k, v in doc['source'].items() if k not in {'reviewer', 'reviewed_at'}}
        source['transcript_status'] = 'reviewed'
        doc = self.store.source(SourceEdit(expected_revision=doc['revision'], reviewer='Test listener', source=source))
        fact = {k: v for k, v in doc['facts'][2].items() if k not in {'reviewer', 'reviewed_at'}}
        fact['input_supported'] = 'yes'
        self.store.fact(FactEdit(expected_revision=doc['revision'], reviewer='Test listener', action='approve', fact=fact))
        doc = self.store.read()
        cue = next(c for c in doc['ingestion']['cues'] if 'and last loans' in c['text'])
        doc = self.resolve(decision='corrected', changes=[dict(cue_id=cue['id'], text='Synthetic corrected wording after an explicit test decision.')])
        self.assertEqual(doc['source']['transcript_status'], 'pending')
        self.assertEqual(doc['facts'][2]['status'], 'pending')
        self.assertEqual(doc['facts'][2]['input_supported'], 'unknown')
        self.assertIsNone(doc['facts'][2]['reviewer'])

    def test_original_checksum_change_stops_reextraction(self):
        doc = self.ingest()
        path = self.folder / doc['ingestion']['raw_file']
        path.write_bytes(b'Tampered synthetic test file')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.ingest()
        self.assertEqual(self.store.read()['revision'], doc['revision'])


class CaptionApiTests(unittest.TestCase):
    def test_synthetic_api_isolation_and_real_clearance_gate(self):
        from fastapi.testclient import TestClient
        from backend.app import main
        with tempfile.TemporaryDirectory() as folder:
            real, synthetic = main.store, main.synthetic_store
            main.store = Store(Path(folder) / 'real')
            main.synthetic_store = Store(Path(folder) / 'synthetic', SYNTHETIC_SEED)
            try:
                with TestClient(main.app, base_url='http://127.0.0.1:8000', client=('127.0.0.1', 9999)) as client:
                    headers = {'Origin': 'http://127.0.0.1:5173', 'X-ONAB-Admin': '1'}
                    body = dict(expected_revision=0, reviewer='Synthetic test operator')
                    with patch('backend.app.captions.fetch_official') as fetch:
                        response = client.post('/admin/captions/ingest', json=body, headers=headers)
                        self.assertEqual(response.status_code, 422)
                        response = client.post('/admin/captions/ingest?synthetic=true', json=body, headers=headers)
                        self.assertEqual(response.status_code, 200)
                        fetch.assert_not_called()
                    data = response.json()
                    self.assertEqual(data['ingestion']['kind'], 'synthetic')
                    self.assertEqual(len(data['ingestion']['suggestions']), 15)
                    self.assertEqual(client.get('/admin/workspace').json()['workspace']['revision'], 0)
                    self.assertNotIn('ingestion', client.get('/admin/workspace').json()['workspace'])
                    freeze = dict(expected_revision=data['revision'], reviewer='Test', notes='Test')
                    self.assertEqual(client.post('/admin/freeze?synthetic=true', json=freeze, headers=headers).status_code, 422)
            finally:
                main.store, main.synthetic_store = real, synthetic
