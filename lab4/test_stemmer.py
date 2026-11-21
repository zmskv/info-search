from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).with_name("stemmer.py")


class StemmerTests(unittest.TestCase):
    def run_cli(self, text):
        answer = subprocess.check_output([sys.executable, SCRIPT], input=text, text=True)
        return [line.split() for line in answer.splitlines()]

    def test_nouns_with_yo_and_case_endings(self):
        self.assertEqual(self.run_cli("Берёза берёзы берёзой\nкорабль корабли кораблями"),
                         [["берез"] * 3, ["корабл"] * 3])

    def test_reflexives_and_verb_suffixes(self):
        self.assertEqual(self.run_cli("улыбалась улыбались\nделавшись делав\nделаю делали"),
                         [["улыба"] * 2, ["дела"] * 2, ["дела"] * 2])

    def test_mixed_tokens_are_preserved(self):
        self.assertEqual(self.run_cli("F-16 3,14 email@example.ru северо-запад Julia"),
                         [["f-16", "3,14", "email@example.ru", "северо-запад", "julia"]])

    def test_known_collisions_and_missed_forms(self):
        self.assertEqual(self.run_cli("сталь стали\nшёл идти"), [["стал"] * 2, ["шел", "идт"]])


if __name__ == "__main__":
    unittest.main()
