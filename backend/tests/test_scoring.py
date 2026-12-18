import copy
import subprocess
import sys
import unittest
from backend.app.scoring import ROOT, load, score


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.dataset = load(ROOT / "data/fixtures/council-demo.json")
        self.report = load(ROOT / "data/fixtures/mock-report.json")
        self.config = load(ROOT / "data/categories.json")

    def run_score(self):
        return score(self.dataset, self.report, self.config)

    def test_errors_and_empty_categories(self):
        result = self.run_score()
        self.assertEqual([r["status"] for r in result["claims"]], ["contradicted", "contradicted", "correct"])
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(metrics["number"]["rate"], 0.5)
        self.assertIsNone(metrics["quote"]["rate"])
        self.assertEqual(result["kind"], "mock")

    def test_unknown_reference_uncertain(self):
        self.report["claims"][0]["fact_id"] = "novel"
        self.assertEqual(self.run_score()["claims"][0]["status"], "uncertain")

    def test_pending_and_outside_input_uncertain(self):
        for key, value in [("input_supported", False), ("verification_status", "pending")]:
            original = copy.deepcopy(self.dataset)
            self.dataset["facts"][0][key] = value
            self.assertEqual(self.run_score()["claims"][0]["status"], "uncertain")
            self.dataset = original

    def test_actual_kinds_rejected(self):
        self.report["kind"] = "actual"
        with self.assertRaises(ValueError): self.run_score()
        self.report["kind"] = "mock"
        self.dataset["kind"] = "pilot"
        with self.assertRaises(ValueError): self.run_score()

    def test_category_mismatch_rejected(self):
        self.report["claims"][0]["category"] = "speaker"
        with self.assertRaises(ValueError): self.run_score()

    def test_claim_not_in_summary_rejected(self):
        self.report["claims"][0]["text"] = "Not present"
        with self.assertRaises(ValueError): self.run_score()

    def test_modular_categories(self):
        self.config["categories"].append({"id": "future", "label": "Future"})
        self.assertIsNone(self.run_score()["metrics"][-1]["rate"])

    def test_duplicate_claim_rejected(self):
        self.report["claims"].append(self.report["claims"][0])
        with self.assertRaises(ValueError): self.run_score()

    def test_reproducible_and_input_sensitive(self):
        original = self.run_score()
        self.assertEqual(original, self.run_score())
        self.report["id"] = "changed"
        self.assertNotEqual(original["input_hashes"], self.run_score()["input_hashes"])

    def test_public_export_forbidden(self):
        target = ROOT / "results/published/forbidden.json"
        result = subprocess.run([sys.executable, "-m", "backend.app.scoring", "--output", str(target)],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("real publication paths are forbidden", result.stderr)
        self.assertFalse(target.exists())
