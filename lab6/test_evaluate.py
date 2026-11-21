import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from evaluate import RUNS

HERE = Path(__file__).resolve().parent
CLI = [sys.executable, HERE / "evaluate.py", "score"]


class MetricPipelineTests(unittest.TestCase):
    def fixture(self, ranking, grades):
        with tempfile.TemporaryDirectory() as folder:
            pool = Path(folder) / "pool.json"
            qrels = Path(folder) / "qrels.tsv"
            pool.write_text(json.dumps({"documents": len(grades), "queries": [
                {"id": "01", "query": "запрос", "runs": {run: ranking for run in RUNS},
                 "candidates": {doc: f"Doc {doc}" for doc in grades}}
            ]}), encoding="utf-8")
            labels = [f"01\t{doc}\t{grade}\n" for doc, grade in grades.items()]
            qrels.write_text("qid\tdoc\tgrade\n" + "".join(labels), encoding="utf-8")
            run = subprocess.check_output([*CLI, "--pool", pool, "--qrels", qrels], text=True)
        return json.loads(run)["mean"]["boolean_prefer_exact"]

    def test_metrics_on_known_order(self):
        result = self.fixture(["a", "b", "c"], {"a": 1, "b": 3, "c": 2})["3"]
        dcg = 1 + 7 / math.log2(3) + 3 / 2
        self.assertEqual(result["P"], 2 / 3)
        self.assertAlmostEqual(result["DCG"], dcg)
        self.assertAlmostEqual(result["NDCG"], dcg / (7 + 3 / math.log2(3) + 1 / 2))
        self.assertAlmostEqual(result["ERR"], 1 / 8 + 7 / 8 * 7 / 8 / 2 + 7 / 8 * 1 / 8 * 3 / 8 / 3)

    def test_empty_top_and_fixed_precision_denominator(self):
        self.assertEqual(self.fixture([], {"a": 0})["5"], dict(P=0, DCG=0, NDCG=0, ERR=0))
        self.assertEqual(self.fixture(["a"], {"a": 3})["5"]["P"], 0.2)

    def test_full_cli_run(self):
        result = json.loads(subprocess.check_output(CLI, text=True))
        self.assertEqual(result["documents"], 30000)
        self.assertEqual(result["queries"], 30)
        self.assertEqual(len(result["per_query"]), 30)
        self.assertGreater(result["judgments"], 250)
        self.assertTrue(all(0 <= v["NDCG"] <= 1 for data in result["mean"].values() for v in data.values()))

    def test_missing_judgment_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "qrels.tsv"
            missing.write_text("qid\tdoc\tgrade\n", encoding="utf-8")
            run = subprocess.run([*CLI, "--qrels", missing], capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("Расхождения пула и разметки", run.stderr)


if __name__ == "__main__":
    unittest.main()
