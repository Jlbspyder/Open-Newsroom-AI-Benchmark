import json
import tempfile
import unittest
from pathlib import Path

from backend.app.annotations import SEED, Store, FactEdit, SourceEdit, Freeze, Conflict, fingerprint


class AnnotationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.store = Store(self.folder)
        self.doc = self.store.read()

    def tearDown(self):
        self.temp.cleanup()

    def edit_fact(self, action="save", index=0, **changes):
        doc = self.store.read()
        fact = {k: v for k, v in doc["facts"][index].items() if k not in {"reviewer", "reviewed_at"}}
        fact.update(changes)
        return self.store.fact(FactEdit(expected_revision=doc["revision"], reviewer="Test reviewer", action=action, fact=fact))

    def clear_source(self):
        doc = self.store.read()
        source = {k: v for k, v in doc["source"].items() if k not in {"reviewer", "reviewed_at"}}
        source.update(rights_status="cleared", rights_notes="Synthetic test permission only.",
                      rights_evidence_url="https://example.org/test-permission", transcript_status="reviewed",
                      transcript_original="Synthetic input: the loan limit is ten dollars.",
                      transcript_reviewed="Synthetic input: the loan limit is ten dollars.",
                      correction_notes="Test-only input; no changes.", boundary_notes="Synthetic test boundary.")
        return self.store.source(SourceEdit(expected_revision=doc["revision"], reviewer="Test reviewer", source=source))

    def approved_workspace(self):
        # All test decisions are isolated in a disposable directory, never the real seed.
        self.clear_source()
        self.edit_fact("approve", transcript_excerpt="loan limit is ten dollars", input_supported="yes")
        for index in range(1, len(self.doc["facts"])):
            self.edit_fact("uncertain", index=index)

    def freeze(self):
        return self.store.freeze(Freeze(expected_revision=self.store.read()["revision"], reviewer="Test reviewer", notes="Synthetic test freeze"))

    def test_seed_is_pending_without_copied_transcripts(self):
        self.assertEqual(len(self.doc["facts"]), 15)
        self.assertTrue(all(f["status"] == "pending" and not f["transcript_excerpt"] for f in self.doc["facts"]))
        self.assertFalse(self.doc["source"]["transcript_original"])
        self.assertEqual(self.doc["freezes"], [])

    def test_save_reload_and_review_history(self):
        result = self.edit_fact(notes="Human correction pending", status="approved")
        self.assertEqual(result["facts"][0]["status"], "pending")
        self.assertIsNone(result["facts"][0]["reviewer"])
        self.assertEqual(Store(self.folder).read(), result)
        self.assertEqual(result["history"][0]["reviewer"], "Test reviewer")

    def test_clearance_and_evidence_gates(self):
        with self.assertRaisesRegex(ValueError, "not been cleared"):
            self.edit_fact("approve")
        with self.assertRaisesRegex(ValueError, "before storing"):
            self.edit_fact(transcript_excerpt="Uncleared material")
        self.clear_source()
        with self.assertRaisesRegex(ValueError, "exact excerpt"):
            self.edit_fact("approve", input_supported="yes", transcript_excerpt="Not present")
        with self.assertRaisesRegex(ValueError, "exact excerpt"):
            self.edit_fact("approve", input_supported="no", transcript_excerpt="loan limit")

    def test_no_source_text_before_clearance(self):
        source = {k: v for k, v in self.doc["source"].items() if k not in {"reviewer", "reviewed_at"}}
        source["transcript_original"] = "Uncleared test text"
        with self.assertRaisesRegex(ValueError, "Do not save source text"):
            self.store.source(SourceEdit(expected_revision=0, reviewer="Test", source=source))
        self.assertFalse((self.folder / "workspace.json").exists())

    def test_conflicting_revision_rejected(self):
        self.edit_fact()
        with self.assertRaises(Conflict):
            self.store.freeze(Freeze(expected_revision=0, reviewer="Test", notes="stale"))

    def test_approval_is_explicit_and_edit_invalidates_it(self):
        self.clear_source()
        result = self.edit_fact("approve", input_supported="yes", transcript_excerpt="loan limit")
        self.assertEqual(result["facts"][0]["reviewer"], "Test reviewer")
        result = self.edit_fact(statement="Changed statement")
        self.assertEqual(result["facts"][0]["status"], "pending")

    def test_source_edit_invalidates_approvals_and_preserves_history(self):
        self.clear_source()
        self.edit_fact("approve", input_supported="yes", transcript_excerpt="loan limit")
        result = self.clear_source()
        self.assertEqual(result["facts"][0]["status"], "pending")
        self.assertTrue(any(h["action"] == "fact:approve" for h in result["history"]))

    def test_manual_fact_and_rejection(self):
        self.edit_fact(id="lb-20200414-manual-1", statement="A manually proposed fact", completeness=False)
        self.assertEqual(len(self.store.read()["facts"]), 16)
        result = self.edit_fact("reject", index=15, notes="Not relevant")
        self.assertEqual(result["facts"][-1]["status"], "rejected")

    def test_freeze_requires_source_review_and_resolved_facts(self):
        with self.assertRaisesRegex(ValueError, "not been cleared"):
            self.freeze()
        self.clear_source()
        with self.assertRaisesRegex(ValueError, "pending fact"):
            self.freeze()

    def test_zero_approved_facts_cannot_freeze(self):
        self.clear_source()
        for index in range(len(self.doc["facts"])):
            self.edit_fact("reject", index=index)
        with self.assertRaisesRegex(ValueError, "At least one"):
            self.freeze()

    def test_freeze_is_versioned_hashed_and_excludes_uncertain(self):
        self.approved_workspace()
        self.freeze()
        path = self.folder / "frozen/v0001.json"
        original = path.read_bytes()
        snapshot = json.loads(original)
        self.assertEqual(len(snapshot["facts"]), 1)
        self.assertEqual(len(snapshot["unscored_facts"]), 14)
        digest = snapshot.pop("sha256")
        self.assertEqual(digest, fingerprint(snapshot))
        self.assertFalse(snapshot["public"])
        self.freeze()
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue((self.folder / "frozen/v0002.json").exists())
        self.assertEqual(json.loads(SEED.read_text())["revision"], 0)

    def test_unknown_categories_and_unsafe_urls_rejected(self):
        for change in [{"categories": ["new-ranking"]}, {"source_url": "javascript:alert(1)"}, {"statement": " "}]:
            with self.assertRaises(ValueError):
                self.edit_fact(**change)


class AdminApiTests(unittest.TestCase):
    def test_local_write_protection_and_persistence(self):
        from fastapi.testclient import TestClient
        from backend.app import main
        with tempfile.TemporaryDirectory() as folder:
            old = main.store
            main.store = Store(folder)
            try:
                with TestClient(main.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12345)) as client:
                    self.assertEqual(client.get("/admin/workspace").status_code, 200)
                    doc = main.store.read()
                    fact = {k: v for k, v in doc["facts"][0].items() if k not in {"reviewer", "reviewed_at"}}
                    body = dict(expected_revision=0, reviewer="Test human", action="save", fact=fact)
                    self.assertEqual(client.put("/admin/fact", json=body).status_code, 403)
                    bad = {"Origin": "https://evil.example", "X-ONAB-Admin": "1"}
                    self.assertEqual(client.put("/admin/fact", json=body, headers=bad).status_code, 403)
                    headers = {"Origin": "http://127.0.0.1:5173", "X-ONAB-Admin": "1"}
                    self.assertEqual(client.put("/admin/fact", json=body, headers=headers).status_code, 200)
                    self.assertEqual(client.put("/admin/fact", json=body, headers=headers).status_code, 409)
                    self.assertEqual(client.get("/health").json()["mode"], "mock-only")
                    self.assertEqual(client.get("/admin/workspace", headers={"Host": "evil.example"}).status_code, 403)
            finally:
                main.store = old
