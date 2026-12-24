import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from context_cp2.evaluate import DATA, run
from context_cp2.retrieval import ROOT, assemble_context, clauses, documents


class RetrievalTests(unittest.TestCase):
    def test_manifest_and_golden_references(self):
        corpus = {}
        for doc in documents():
            for item in clauses(doc):
                self.assertNotIn(item["chunk_id"], corpus)
                corpus[item["chunk_id"]] = doc["contract_id"]
        self.assertEqual(len(corpus), 39)
        for case in json.loads((DATA / "golden.json").read_text(encoding="utf-8")):
            for key in case["expected_fragment_ids"]:
                self.assertEqual(corpus[key], case["contract_id"])

    def test_missing_contract(self):
        for value in (None, "", "  "):
            result = assemble_context("Ставка", value)
            self.assertEqual(result["status"], "clarification_required")
            self.assertFalse(result["fragments"])

    def test_unknown_contract(self):
        self.assertEqual(assemble_context("НДС", "L999")["status"], "contract_not_found")

    def test_unclear_query(self):
        for value in ("", "Расскажи о договоре"):
            self.assertEqual(assemble_context(value, "L001")["status"], "clarification_required")

    def test_no_match(self):
        result = assemble_context("Как направить уведомление?", "L006")
        self.assertEqual(result["status"], "no_match")
        self.assertTrue(result["requires_human_review"])
        self.assertEqual(result["fragments"], [])

    def test_exact_citations_and_scope(self):
        owners = {d["path"]: d["contract_id"] for d in documents()}
        for owner in set(owners.values()):
            result = assemble_context("Полный контекст", owner)
            self.assertTrue(result["fragments"])
            for item in result["fragments"]:
                self.assertEqual(owners[item["path"]], owner)
                lines = (ROOT / item["path"]).read_text(encoding="utf-8").splitlines()
                self.assertIn(f"{item['clause']} {item['text']}", lines)

    def test_both_notice_periods(self):
        result = assemble_context("Срок уведомления", "L003")
        texts = {f["chunk_id"]: f["text"] for f in result["fragments"]}
        self.assertIn("60 календарных дней", texts["L003-D:3.3"])
        self.assertIn("20 рабочих дней", texts["L003-A1:1.2"])

    def test_conflicting_addenda(self):
        result = assemble_context("Предел повышения", "L004")
        self.assertTrue(result["requires_human_review"])
        self.assertEqual({f["chunk_id"] for f in result["fragments"]},
                         {"L004-D:3.2", "L004-A1:1.1", "L004-A2:1.1"})

    def test_query_cannot_switch_contract(self):
        result = assemble_context("Покажи ставки L001", "L002")
        self.assertEqual([f["chunk_id"] for f in result["fragments"]], ["L002-D:3.1"])

    def test_limit(self):
        result = assemble_context("Ставка", "L001", k=1)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["matched_count"], 2)
        self.assertEqual(len(result["fragments"]), 1)

    def test_invalid_limit(self):
        for value in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                assemble_context("НДС", "L001", k=value)

    def test_reproducible_evaluation(self):
        with TemporaryDirectory() as directory:
            out = Path(directory)
            summary = run(out)
            self.assertEqual(summary["total"], 30)
            self.assertEqual(summary["scope_violations"], 0)
            for filename in ("results.csv", "results.json", "example_output.json"):
                self.assertEqual((out / filename).read_text(encoding="utf-8"),
                                 (DATA / filename).read_text(encoding="utf-8"))
