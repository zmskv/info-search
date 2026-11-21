"""Generate additional workload records from local articles, without network I/O."""

import argparse
import json
from pathlib import Path
from random import Random
import re

SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])")


def variant(text, rng):
    paragraphs = [part for part in text.splitlines() if part.strip()]
    # Retain the lead and keep the relative order of remaining paragraphs.
    first, *rest = paragraphs
    if len(rest) >= 2:
        del rest[rng.randrange(len(rest))]
    else:
        sentences = SENTENCE_BREAK.split(first)
        if len(sentences) >= 3:
            del sentences[rng.randrange(1, len(sentences) - 1)]
            first = " ".join(sentences)
        elif rest:
            rest.clear()
        else:
            return None
    return "\n".join([first, *rest])


def generate(corpus, out, total, seed):
    paths = sorted(corpus.glob("*.json"))
    if not paths:
        raise ValueError("Исходный корпус пуст")
    count = max(total - len(paths), 0)
    rng = Random(seed)
    rng.shuffle(paths)
    selected = []
    for path in paths:
        if len(selected) == count:
            break
        source = json.loads(path.read_text(encoding="utf-8"))
        text = variant(source["text"], rng) if source["text"].strip() else None
        if text and len(text) >= 1000 and text != source["text"]:
            selected.append((path, source, text))
    if len(selected) != count:
        raise ValueError(f"Можно получить только {len(selected)} из {count} вариантов")
    names = {f"variant-{path.stem}.json" for path, _, _ in selected}
    out.mkdir(parents=True, exist_ok=True)
    if any(path.name not in names for path in out.glob("*.json")):
        raise ValueError("Папка уже содержит другой набор JSON. Укажите новую папку.")
    for path, source, text in selected:
        record = {
            "id": f"variant-{path.stem}", "synthetic": True, "source_pageid": source.get("pageid"),
            "title": source["title"] + " [вариант]", "source_url": source.get("url", ""),
            "text": text,
        }
        (out / f"variant-{path.stem}.json").write_text(
            json.dumps(record, ensure_ascii=False), encoding="utf-8"
        )
    print(json.dumps({"source_documents": len(paths), "synthetic_documents": count,
                      "total_documents": len(paths) + count}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--total", type=int, default=30000)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    try:
        generate(args.corpus, args.out, args.total, args.seed)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
