import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("main.py")


class FrequencyTests(unittest.TestCase):
    def test_counts_order_and_zipf(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for i, text in enumerate(("Ёлка елка дерево", "ель дерево ель чай")):
                (folder / f"{i}.json").write_text(json.dumps({"text": text}), encoding="utf-8")
            output = folder / "data.csv"
            run = subprocess.check_output([sys.executable, SCRIPT, "--corpus", folder,
                                           "--csv", output], text=True)
            stats = json.loads(run)
            self.assertEqual((stats["documents"], stats["tokens"], stats["terms"], stats["hapax"]),
                             (2, 7, 4, 1))
            with output.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([r["term"] for r in rows], ["дерево", "елка", "ель", "чай"])
            self.assertEqual([float(r["zipf"]) for r in rows], [2, 1, 2 / 3, 0.5])

    def test_empty_corpus_fails_with_message(self):
        with tempfile.TemporaryDirectory() as folder:
            run = subprocess.run([sys.executable, SCRIPT, "--corpus", folder],
                                 capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("не содержит токенов", run.stderr)


if __name__ == "__main__":
    unittest.main()
