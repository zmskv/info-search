"""Frequency ranks and comparison with Zipf's law on the lab 1 corpus."""

import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lab4"))
from stemmer import terms


def analyze(paths):
    start = time.perf_counter()
    frequencies = Counter()
    bytes_read = documents = 0
    for path in paths:
        body = json.loads(path.read_text(encoding="utf-8"))["text"]
        bytes_read += len(body.encode("utf-8"))
        frequencies.update(terms(body))
        documents += 1
    ranked = sorted(frequencies.items(), key=lambda item: (-item[1], item[0]))
    if not ranked:
        raise ValueError("Корпус не содержит токенов")
    stats = {"documents": documents, "text_bytes": bytes_read, "terms": len(ranked),
             "tokens": frequencies.total(), "hapax": sum(f == 1 for f in frequencies.values()),
             "seconds": time.perf_counter() - start}
    logs = [(math.log(rank), math.log(freq))
            for rank, (_, freq) in enumerate(ranked[:10000], 1) if rank >= 10 and freq > 1]
    if len(logs) >= 2:
        x_mean, y_mean = (sum(values) / len(logs) for values in zip(*logs))
        slope = sum((x - x_mean) * (y - y_mean) for x, y in logs)
        slope /= sum((x - x_mean) ** 2 for x, _ in logs)
        stats["slope_r10_r10000"] = slope
    return ranked, stats


def draw(ranked, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ranks = range(1, len(ranked) + 1)
    first = ranked[0][1]
    figure, ax = plt.subplots(figsize=(7.1, 4.1), layout="constrained")
    ax.loglog(ranks, [freq for _, freq in ranked], color="#163a62", lw=1.7, label="Частоты корпуса")
    ax.loglog(ranks, [first / r for r in ranks], color="#a3431e", ls="--", lw=1.5,
              label=r"Закон Ципфа $f(1)/r$")
    ax.set(xlabel="Ранг термина", ylabel="Число вхождений")
    ax.grid(which="major", color="#dce2ea")
    ax.legend(loc="upper right", frameon=False)
    figure.savefig(destination)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, action="append",
                        help="Папка с JSON, опцию можно задать несколько раз")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--csv", type=Path, help="Сохранить все частоты и значения закона Ципфа")
    parser.add_argument("--plot", type=Path)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit должен быть больше нуля")
    try:
        folders = args.corpus or [HERE.parent / "lab1/corpus/wikipedia"]
        for folder in folders:
            if not folder.is_dir():
                raise ValueError(f"Папка корпуса не найдена: {folder}")
        paths = [path for folder in folders for path in sorted(folder.glob("*.json"))]
        ranked, stats = analyze(paths[:args.limit])
        if args.csv:
            args.csv.parent.mkdir(parents=True, exist_ok=True)
            with args.csv.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(("rank", "term", "frequency", "zipf"))
                for rank, (term, count) in enumerate(ranked, 1):
                    writer.writerow((rank, term, count, ranked[0][1] / rank))
        if args.plot:
            args.plot.parent.mkdir(parents=True, exist_ok=True)
            draw(ranked, args.plot)
    except (OSError, ValueError, ImportError) as error:
        parser.exit(1, f"{error}\n")
    checkpoints = [1, 2, 3, 4, 5, 10, 100, 1000, 10000, 100000, len(ranked)]
    stats["sample"] = {r: [*ranked[r - 1], ranked[0][1] / r]
                       for r in checkpoints if r <= len(ranked)}
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
