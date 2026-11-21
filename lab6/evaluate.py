"""Pool four runs and score three systems plus an exact-form ablation."""

import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lab7-8"))
from database import URI, articles, connect, inspect, records
from main import ROOT, Search

CUTS = (1, 3, 5)
RUNS = ("boolean_prefer_exact", "mongo_text", "title_cosine", "boolean_exact", "boolean_stem")
WORDS = re.compile(r"[^\W_]+")


def surface(text):
    return WORDS.findall(text.lower().replace("ё", "е"))


def rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream, delimiter="\t")


def score(ranking, grades, k):
    values = [grades[doc] for doc in ranking[:k]]
    ideal = sorted(grades.values(), reverse=True)[:k]

    def dcg(relevance):
        return sum((2 ** grade - 1) / math.log2(rank + 1)
                   for rank, grade in enumerate(relevance, 1))

    earned, maximum = dcg(values), dcg(ideal)
    continuation = 1
    err = 0
    for rank, grade in enumerate(values, 1):
        right = (2 ** grade - 1) / 8
        err += continuation * right / rank
        continuation *= 1 - right
    return {"P": sum(grade >= 2 for grade in values) / k, "DCG": earned,
            "NDCG": earned / maximum if maximum else 0, "ERR": err}


def unique_sources(hits):
    first = {}
    for source in hits:
        first[source] = None
        if len(first) == 5:
            break
    return list(first)


class Alternatives:
    def __init__(self, collection, catalog):
        self.collection = collection
        self.df = Counter()
        self.titles = {row["_id"]: row["title"] for row in catalog}
        self.source_ids = [row["source_id"] for row in catalog]
        self.headings = []
        for row in catalog:
            heading = Counter(surface(row["title"]))
            self.headings.append(heading)
            self.df.update(heading.keys())
        self.idf = {word: 1 + math.log((len(catalog) + 1) / (count + 1))
                    for word, count in self.df.items()}
        self.norms = [self.norm(title) for title in self.headings]

    def norm(self, counts):
        return math.sqrt(sum((frequency * self.idf.get(word, 0)) ** 2
                             for word, frequency in counts.items()))

    def text_search(self, query):
        words = dict.fromkeys(surface(query))
        if not words:
            return []
        score = {"$meta": "textScore"}
        cursor = self.collection.find({"$text": {"$search": " ".join(words)}},
                                      {"source_id": 1, "score": score})
        with cursor.sort([("score", score), ("_id", 1)]).batch_size(20) as hits:
            return unique_sources(row["source_id"] for row in hits)

    def cosine(self, query):
        tokens = Counter(surface(query))
        norm = self.norm(tokens)
        if not norm:
            return []
        hits = []
        for doc, (title, title_norm) in enumerate(zip(self.headings, self.norms)):
            dot = sum(frequency * title.get(word, 0) * self.idf.get(word, 0) ** 2
                      for word, frequency in tokens.items())
            if dot:
                hits.append((dot / (norm * title_norm), doc))
        hits.sort(key=lambda hit: (-hit[0], hit[1]))
        return unique_sources(self.source_ids[doc] for _, doc in hits)


def pool(uri, stem_index, exact_index, query_file):
    with connect(uri) as client:
        db = articles(client)
        catalog = list(records(db, {"title": 1, "source_id": 1, "url": 1}))
        alternative = Alternatives(db, catalog)
        experiments = []
        with Search(stem_index, exact_index) as preferred, Search(stem_index) as stemmed:
            exact = preferred.exact
            expected = [(row["title"], row["url"]) for row in catalog]
            if preferred.records != expected:
                raise ValueError("Индекс и каталог MongoDB различаются")
            for item in rows(query_file):
                query = item["query"]

                def boolean(search):
                    return unique_sources(alternative.source_ids[i] for i in search.find(query)[0])

                runs = {
                    "boolean_prefer_exact": boolean(preferred),
                    "boolean_stem": boolean(stemmed),
                    "mongo_text": alternative.text_search(query),
                    "title_cosine": alternative.cosine(query),
                    "boolean_exact": boolean(exact),
                }
                candidates = {doc: alternative.titles[doc]
                              for doc in sorted(set().union(*runs.values()))}
                experiments.append({**item, "runs": runs, "candidates": candidates})
        return {"documents": len(catalog), "database": inspect(client), "queries": experiments}


def evaluate(pool_data, qrels):
    labels = {}
    for row in rows(qrels):
        key = row["qid"], row["doc"]
        grade = int(row["grade"])
        if key in labels or grade not in range(4):
            raise ValueError(f"Некорректная повторная или неизвестная оценка {key}")
        labels[key] = grade
    expected = {(query["id"], doc) for query in pool_data["queries"]
                for doc in query["candidates"]}
    if labels.keys() != expected:
        raise ValueError(f"Расхождения пула и разметки: {sorted(labels.keys() ^ expected)[:12]}")

    details = []
    for query in pool_data["queries"]:
        grades = {doc: labels[query["id"], doc] for doc in query["candidates"]}
        metrics = {run: {str(k): score(ranking, grades, k) for k in CUTS}
                   for run, ranking in query["runs"].items()}
        details.append({"id": query["id"], "query": query["query"], "metrics": metrics})
    means = {run: {
        str(k): {metric: sum(item["metrics"][run][str(k)][metric] for item in details) / len(details)
                 for metric in ("P", "DCG", "NDCG", "ERR")}
        for k in CUTS} for run in RUNS}
    return {"documents": pool_data["documents"], "queries": len(details), "judgments": len(labels),
            "mean": means, "per_query": details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    gather = commands.add_parser("pool")
    gather.add_argument("--mongo-uri", default=URI)
    gather.add_argument("--stem-index", type=Path, default=ROOT / "build/stem.idx")
    gather.add_argument("--exact-index", type=Path, default=ROOT / "build/exact.idx")
    gather.add_argument("--queries", type=Path, default=HERE / "queries.tsv")
    scoring = commands.add_parser("score")
    scoring.add_argument("--pool", type=Path, default=HERE / "pool.json")
    scoring.add_argument("--qrels", type=Path, default=HERE / "qrels.tsv")
    args = parser.parse_args()
    if args.command == "pool":
        from pymongo.errors import PyMongoError
        try:
            result = pool(args.mongo_uri, args.stem_index, args.exact_index, args.queries)
        except PyMongoError as error:
            raise ValueError(str(error)) from error
    else:
        result = evaluate(json.loads(args.pool.read_text(encoding="utf-8")), args.qrels)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(str(error))
