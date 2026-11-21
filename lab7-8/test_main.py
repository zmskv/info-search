import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
CLI = [sys.executable, ROOT / "main.py"]


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.root = Path(cls.directory.name)
        cls.corpus = cls.root / "corpus"
        cls.corpus.mkdir()
        cls.index = cls.root / "test.idx"
        records = [
            ("Раз & <два>", "https://example.org/one?a=1&b=2", "Новый город маяк"),
            ("Второй", "https://example.org/two", "город новый мост"),
            ("Третий", "", "новый красивый город мост"),
            ("Четвёртый", "", "город город ёлка юлия"),
            ("Без слов", "", ""),
            ("Новый", "", "новый"),
            ("Город", "", "город"),
        ]
        records.extend((f"Документ {i}", "", "массовый") for i in range(53))
        for i, (title, url, body) in enumerate(records):
            (cls.corpus / f"{i:03}.json").write_text(
                json.dumps({"title": title, "url": url, "text": body}, ensure_ascii=False),
                encoding="utf-8",
            )
        cls.stats = cls.build(cls.index, "exact")

    @classmethod
    def build(cls, index, mode, corpus=None):
        return json.loads(subprocess.check_output(
            [*CLI, "build", "--mode", mode, "--corpus", corpus or cls.corpus, "--index", index],
            text=True,
        ))

    def query(self, *queries, index=None):
        run = subprocess.run([*CLI, "search", "--index", index or self.index, "--limit", "60"],
                             input="\n".join(queries) + "\n", capture_output=True, text=True, check=True)
        return [json.loads(line) for line in run.stdout.splitlines()]

    def assert_ids(self, query, expected, index=None):
        result, = self.query(query, index=index)
        self.assertEqual(result["total"], len(expected))
        self.assertEqual([doc["doc_id"] for doc in result["results"]], expected)

    def test_index_catalog_and_position_counts(self):
        self.assertEqual((self.stats["documents"], self.stats["positions"], self.stats["pairs"]),
                         (60, 69, 68))
        self.assertEqual(self.index.read_bytes()[:8], b"MAIIR01\0")
        row = self.query("маяк")[0]["results"][0]
        self.assertEqual((row["title"], row["url"]),
                         ("Раз & <два>", "https://example.org/one?a=1&b=2"))

    def test_intersection_union_precedence_and_parentheses(self):
        self.assert_ids("новый && город && мост", [1, 2])
        self.assert_ids("новый  город !мост", [0])
        self.assert_ids("маяк OR город AND мост", [0, 1, 2])
        self.assert_ids("(маяк || город) AND мост", [1, 2])
        self.assert_ids("NOT NOT маяк OR маяк", [0])

    def test_unknown_and_complement(self):
        self.assert_ids("неологизм", [])
        self.assert_ids("!неологизм", list(range(60)))
        self.assert_ids("!несуществующее && !новый && !город && !массовый", [4])

    def test_phrase_adjacency_and_document_boundary(self):
        self.assert_ids('"новый город"', [0])
        self.assert_ids('«город новый»', [1])
        self.assert_ids('"город город" || маяк', [0, 3])
        self.assert_ids('"новый город город"', [])
        self.assert_ids('"новый город" && !маяк', [])

    def test_cyrillic_and_mode_round_trip(self):
        self.assert_ids("ЁЛКА", [3])
        self.assert_ids("города", [])
        index = self.root / "stem.idx"
        self.build(index, "stem")
        self.assert_ids("города", [0, 1, 2, 3, 6], index=index)

    def test_preferred_surface_form_preserves_boolean_matches(self):
        folder = self.root / "priority"
        folder.mkdir()
        for i, body in enumerate(("города", "город", "городу")):
            (folder / f"{i}.json").write_text(json.dumps({"title": str(i), "text": body}))
        stemmed, exact = folder / "stem.idx", folder / "exact.idx"
        self.build(stemmed, "stem", folder)
        self.build(exact, "exact", folder)
        run = subprocess.check_output(
            [*CLI, "search", "--index", stemmed, "--prefer-exact", exact],
            input="город\n!город\n", text=True,
        )
        hits, negation = map(json.loads, run.splitlines())
        self.assertEqual([doc["doc_id"] for doc in hits["results"]], [1, 0, 2])
        self.assertEqual(negation["total"], 0)

    def test_errors_do_not_interrupt_next_request(self):
        result = self.query("", "(маяк", "маяк)", "маяк &&", '""', '"город', "маяк || || мост",
                            "!" * 150 + "маяк", "маяк")
        self.assertTrue(all("error" in item for item in result[:-1]))
        self.assertEqual(result[-1]["total"], 1)

    def test_corrupt_index_is_rejected(self):
        broken = self.root / "broken.idx"
        broken.write_bytes(self.index.read_bytes()[:-1])
        run = subprocess.run([*CLI, "search", "--index", broken], input="маяк\n",
                             capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("invalid dictionary entry", run.stderr)

    def test_failed_build_preserves_index(self):
        folder = self.root / "invalid"
        folder.mkdir()
        (folder / "broken.json").write_text("{}", encoding="utf-8")
        before = self.index.read_bytes()
        run = subprocess.run([*CLI, "build", "--corpus", folder, "--index", self.index],
                             capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(self.index.read_bytes(), before)

    def test_empty_index(self):
        folder = self.root / "empty"
        folder.mkdir()
        index = self.root / "empty.idx"
        self.assertEqual(self.build(index, "exact", folder)["documents"], 0)
        self.assert_ids("!маяк", [], index=index)

    def test_http_form_escaping_pagination_and_errors(self):
        with subprocess.Popen([*CLI, "serve", "--port", "0", "--index", self.index],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as web:
            try:
                base = web.stdout.readline().strip()

                def get(path):
                    with urlopen(base + path, timeout=5) as response:
                        self.assertEqual(response.headers.get_content_charset(), "utf-8")
                        return response.read().decode()

                self.assertIn('name="q"', get("/"))
                result = get("/?" + urlencode({"q": "маяк"}))
                self.assertIn("Раз &amp; &lt;два&gt;", result)
                self.assertIn("a=1&amp;b=2", result)
                page1 = get("/?" + urlencode({"q": "массовый"}))
                self.assertEqual(page1.count("<li>"), 50)
                self.assertIn("Следующие 50", page1)
                page2 = get("/?" + urlencode({"q": "массовый", "page": 2}))
                self.assertEqual(page2.count("<li>"), 3)
                self.assertIn("Предыдущие 50", page2)
                with self.assertRaises(HTTPError) as error:
                    get("/?" + urlencode({"q": "(маяк"}))
                self.assertEqual(error.exception.code, 400)
                error.exception.close()
            finally:
                web.terminate()


if __name__ == "__main__":
    unittest.main()
