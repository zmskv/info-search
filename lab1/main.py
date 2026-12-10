import argparse
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree.ElementTree import ParseError

import requests
from bs4 import BeautifulSoup

API = "https://ru.wikipedia.org/w/api.php"
session = requests.Session()
session.headers["User-Agent"] = "info-search-lab1/1.0 (student corpus; zmskvxd@gmail.com)"
JUNK = "style, sup.reference, table, .mw-editsection, .navbox, .hatnote, .thumb, .reflist, .noprint, ol.references"
MIN_CHARS = 1000


def api(**params):
    for attempt in range(5):
        try:
            r = session.get(API, params={"format": "json", "formatversion": 2, **params}, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429: 
                time.sleep(int(r.headers.get("Retry-After", 10)))
                continue
        except (requests.RequestException, ValueError):
            pass
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"API failed: {params}")


def random_pages(n=500):
    data = api(action="query", list="random", rnnamespace=0, rnfilterredir="nonredirects", rnlimit=n)
    return [(p["id"], p["title"]) for p in data["query"]["random"]]


def extract_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select(JUNK):
        tag.decompose()
    return "\n".join(t.get_text(" ", strip=True) for t in soup.select("p, h2, h3, li") if t.get_text(strip=True))


def download(page, folder):
    pageid, title = page
    path = folder / str(pageid)
    if path.with_suffix(".json").exists():
        return False
    try:
        parse = api(action="parse", pageid=pageid, prop="text", disableeditsection=1)["parse"]
    except (RuntimeError, KeyError): 
        return False
    html, text = parse["text"], extract_text(parse["text"])
    if len(text) < MIN_CHARS:
        return False
    path.with_suffix(".html").write_text(html, encoding="utf-8")
    path.with_suffix(".json").write_text(json.dumps({
        "url": f"https://ru.wikipedia.org/?curid={pageid}", "source": "wikipedia", "pageid": pageid,
        "title": title, "text": text, "n_chars": len(text), "n_words": len(text.split()),
        "fetched_at": int(time.time()),
    }, ensure_ascii=False), encoding="utf-8")
    return True


def crawl(out, limit, workers):
    folder = out / "wikipedia"
    folder.mkdir(parents=True, exist_ok=True)
    count = len(list(folder.glob("*.json")))
    seen = {int(f.stem) for f in folder.glob("*.json")}
    with ThreadPoolExecutor(workers) as pool:
        while count < limit:
            batch = [p for p in random_pages() if p[0] not in seen][:limit - count]
            seen.update(p[0] for p in batch)
            count += sum(pool.map(lambda p: download(p, folder), batch))
            print(f"total={count}", flush=True)


def corpus_counts(folder, raw_suffix):
    counts = Counter()
    for path in folder.glob("*.json"):
        document = json.loads(path.read_text(encoding="utf-8"))
        body = document["text"]
        counts["docs"] += 1
        counts["raw"] += path.with_suffix(raw_suffix).stat().st_size
        counts["text"] += len(body.encode("utf-8"))
        counts["words"] += document["n_words"]
        counts["letters"] += sum(c.isalpha() for c in body)
        counts["cyrillic"] += sum("а" <= c <= "я" or "А" <= c <= "Я" or c in "ёЁ" for c in body)
    return counts


def print_counts(counts, label=""):
    n = max(counts["docs"], 1)
    raw, text, words = (counts[key] for key in ("raw", "text", "words"))
    cyr = counts["cyrillic"] / max(1, counts["letters"])
    print(f"{label}docs={counts['docs']}  raw={raw/1e6:.1f} MB  text={text/1e6:.1f} MB")
    print(f"avg doc={raw/n/1e3:.1f} KB  avg text={text/n/1e3:.1f} KB  avg words={words/n:.0f}  cyrillic={cyr:.1%}")


def stats(out):
    wikipedia = corpus_counts(out / "wikipedia", ".html")
    nplus1 = corpus_counts(out / "nplus1", ".html")
    if nplus1:
        print_counts(wikipedia, "wikipedia: ")
        print_counts(nplus1, "nplus1: ")
    print_counts(wikipedia + nplus1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, help="целевой размер источника (30000 для Википедии, 10000 для N + 1)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "corpus")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--stats", action="store_true")
    mode.add_argument("--nplus1", action="store_true", help="скачать новости N + 1 по карте сайта")
    a = ap.parse_args()
    if (a.limit is not None and a.limit < 1) or a.workers < 1:
        ap.error("--limit и --workers должны быть положительными")
    try:
        if a.stats:
            stats(a.out)
        elif a.nplus1:
            from nplus1 import collect
            print(f"nplus1={collect(a.out, a.limit or 10000, a.workers, MIN_CHARS)}")
        else:
            crawl(a.out, a.limit or 30000, a.workers)
    except (OSError, ValueError, ParseError) as error:
        ap.exit(1, f"{error}\n")
