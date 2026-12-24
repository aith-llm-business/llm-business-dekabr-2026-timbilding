import json
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from .report import metrics, report
from .run import MODELS, ROOT, run_case


class PipelineTests(unittest.TestCase):
    @patch("economics.run.request_model")
    def test_pipeline(self, api):
        cases = json.loads((ROOT / "evaluation/golden.json").read_text(encoding="utf-8"))

        def mock_reply(model, query, fragments, key):
            message = {"content": "Проверьте условие " + fragments[0]["chunk_id"]}
            return {"usage": {"cost": 0.0001, "prompt_tokens": 120, "completion_tokens": 25},
                    "choices": [{"finish_reason": "stop", "message": message}]}

        api.side_effect = mock_reply
        rows = [run_case(case, model, "") for case in cases for model in MODELS]
        self.assertEqual(api.call_count, 46)
        self.assertEqual(metrics(rows[0])[3], 145)
        self.assertTrue(all(r["solved"] for r in rows))
        lines, svg = report(rows)
        ElementTree.fromstring(svg)
        self.assertIn("0.00230000", "\n".join(lines))
        rows[0]["usd"] = None
        self.assertIsNone(report(rows)[1])
        with self.assertRaises(ValueError):
            report(rows[:-1])

    @patch("economics.run.request_model", side_effect=TimeoutError)
    def test_timeout(self, api):
        case = dict(case_id="test", query="Ставка", contract_id="L001", k=8, expected_status="ok")
        row = run_case(case, MODELS[0], "")
        self.assertFalse(row["solved"])
        self.assertIsNone(row["usd"])
        self.assertIsNone(metrics(row)[3])
        api.assert_called_once()
