"""Reproducible measurements of repeated queries against a loaded index."""

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from main import INDEX, Search

QUERIES = (
    "обсерватория",
    "!неологизмззз",
    "в && и && на",
    "в || и || на",
    "(город || деревня) && !район",
    '"лунный кратер"',
    '"в и на"',
    "музей московского авиационного института",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=INDEX)
    parser.add_argument("--repeats", type=int, default=25)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats должен быть больше нуля")
    started = perf_counter_ns()
    with Search(args.index) as search:
        load_ms = (perf_counter_ns() - started) / 1e6
        results = []
        for query in QUERIES:
            hits, _ = search.find(query)
            compute, roundtrip = [], []
            for _ in range(args.repeats):
                start = perf_counter_ns()
                repeated, elapsed = search.find(query)
                roundtrip.append(perf_counter_ns() - start)
                if repeated != hits:
                    raise RuntimeError(f"Неустойчивый результат: {query}")
                compute.append(elapsed)
            results.append({"query": query, "hits": len(hits),
                            "sample": [search.records[doc][0] for doc in hits[:3]],
                            "engine_ms": median(compute) / 1e6,
                            "roundtrip_ms": median(roundtrip) / 1e6})
        payload = {"documents": len(search.records), "load_ms": load_ms, "repeats": args.repeats,
                   "queries": results}
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
