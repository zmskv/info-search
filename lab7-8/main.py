"""UTF-8 corpus reader and CLI / HTTP adapter for the C search engine."""

import argparse
import html
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, urlencode, urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "lab4"))
from stemmer import terms

ENGINE = ROOT / "build/engine"
CORPUS = ROOT.parent / "lab1/corpus/wikipedia"
INDEX = ROOT / "build/stem.idx"
U32 = struct.Struct("<I")
PARTS = re.compile(r'("(?:[^"]*)"|«[^»]*»|["«»]|&&|\|\||[&|!()]|(?<!\w)(?:AND|OR|NOT)(?!\w))')
OPERATORS = {"AND": "&", "OR": "|", "NOT": "!", "&&": "&", "||": "|"}
PAGE_SIZE = 50
QUERY_LIMIT = 4096


def docs(folders):
    for folder in folders:
        if not folder.is_dir():
            raise ValueError(f"Папка корпуса не найдена: {folder}")
        yield from sorted(folder.glob("*.json"))


def pack(value):
    encoded = value.encode("utf-8")
    return U32.pack(len(encoded)) + encoded


def file_records(paths):
    for path in paths:
        try:
            yield {**json.loads(path.read_text(encoding="utf-8")), "_id": path.name}
        except (TypeError, ValueError) as error:
            raise ValueError(f"{path.name}: {error}") from error


def build(records, count, index, mode):
    index.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    text_bytes = 0
    with tempfile.NamedTemporaryFile(dir=index.parent, delete=False) as temporary:
        destination = Path(temporary.name)
    try:
        with subprocess.Popen([ENGINE, "build", destination], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as process:
            with process.stdin as stream:
                stream.write(struct.pack("<II", mode == "stem", count))
                for record in records:
                    try:
                        body = record["text"]
                        title, url = record["title"], record.get("url", "")
                        tokens = list(terms(body, mode == "stem"))
                        text_bytes += len(body.encode("utf-8"))
                        stream.write(pack(title) + pack(url) + U32.pack(len(tokens)))
                        stream.write(b"".join(map(pack, tokens)))
                    except (KeyError, TypeError, ValueError) as error:
                        raise ValueError(f"{record['_id']}: {error}") from error
            output = process.stdout.read()
            if process.wait():
                raise ValueError("Ошибка построения индекса")
        stats = json.loads(output)
        destination.replace(index)
    finally:
        destination.unlink(missing_ok=True)
    stats.update(mode=mode, text_bytes=text_bytes, index_bytes=index.stat().st_size,
                 seconds=time.perf_counter() - started)
    return stats


def take(stream, length):
    if length > 16 * 1024 * 1024:
        raise ValueError("Слишком длинная строка в индексе")
    data = stream.read(length)
    if len(data) != length:
        raise ValueError("Неполная запись в индексе")
    return data


def metadata(index):
    with index.open("rb") as stream:
        if take(stream, 8) != b"MAIIR01\0":
            raise ValueError("Неизвестный формат индекса")
        mode, count = struct.unpack("<II", take(stream, 8))
        if mode not in (0, 1):
            raise ValueError("Неизвестный режим нормализации")

        def read_string():
            return take(stream, U32.unpack(take(stream, 4))[0]).decode("utf-8")

        return bool(mode), [(read_string(), read_string()) for _ in range(count)]


def translate(raw, stemming):
    if len(raw) > QUERY_LIMIT:
        raise ValueError(f"Запрос длиннее {QUERY_LIMIT} символов")
    pieces = []
    for i, part in enumerate(PARTS.split(raw)):
        if i % 2 == 0:
            pieces.extend("t" + token.encode().hex() for token in terms(part, stemming))
        elif part[0] in '"«»':
            if len(part) == 1:
                raise ValueError("Незакрытая кавычка")
            encoded = [token.encode().hex() for token in terms(part[1:-1], stemming)]
            if not 1 <= len(encoded) <= 128:
                raise ValueError("Фраза должна содержать от 1 до 128 токенов")
            pieces.append("t" + ":".join(encoded))
        else:
            pieces.append(OPERATORS.get(part, part))
    if not pieces:
        raise ValueError("Пустой запрос")
    return " ".join(pieces)


class Search:
    def __init__(self, index, exact_index=None):
        self.stemming, self.records = metadata(index)
        self.exact = None
        self.process = subprocess.Popen([ENGINE, "search", index], encoding="utf-8",
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        if self.process.stdout.readline() != "READY\n":
            self.close()
            raise ValueError("Поисковое ядро не загрузило индекс")
        self.lock = Lock()
        if exact_index is not None:
            try:
                self.exact = Search(exact_index)
                if not self.stemming or self.exact.stemming or self.records != self.exact.records:
                    raise ValueError("Для приоритета словоформ нужны индексы stem и exact одного корпуса")
            except (OSError, ValueError):
                self.close()
                raise

    def close(self):
        if self.exact is not None:
            self.exact.close()
        self.process.stdin.close()
        self.process.wait()
        self.process.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def find(self, query):
        encoded = translate(query, self.stemming)
        with self.lock:
            self.process.stdin.write(encoded + "\n")
            self.process.stdin.flush()
            answer = self.process.stdout.readline().rstrip("\n").split("\t")
        if answer[0] == "ERR":
            raise ValueError(answer[1])
        if answer[0] != "OK":
            raise RuntimeError("Поисковое ядро завершилось")
        elapsed, count = map(int, answer[1:3])
        hits = list(map(int, answer[3:]))
        if len(hits) != count:
            raise RuntimeError("Некорректный ответ поискового ядра")
        if self.exact is not None and hits:
            exact, exact_elapsed = self.exact.find(query)
            literal, expanded = [], []
            position = 0
            for doc in hits:
                while position < len(exact) and exact[position] < doc:
                    position += 1
                if position < len(exact) and exact[position] == doc:
                    literal.append(doc)
                else:
                    expanded.append(doc)
            hits = literal + expanded
            elapsed += exact_elapsed
        return hits, elapsed

    def result(self, query, offset, limit):
        hits, elapsed = self.find(query)
        return {
            "query": query, "total": len(hits), "engine_ns": elapsed,
            "results": [{"doc_id": doc, "title": self.records[doc][0],
                         "url": self.records[doc][1]} for doc in hits[offset:offset + limit]],
        }


STYLE = """
:root { color-scheme: light; color: #202124; font: 16px system-ui, sans-serif; }
body { max-width: 45rem; margin: 3rem auto; padding: 0 1.25rem 2rem; }
form { display: flex; gap: .5rem; flex-wrap: wrap; }
input { flex: 1 1 15rem; min-width: 0; font: inherit; padding: .65em; }
button { padding: .65em 1em; font: inherit; }
li { margin-block: .6rem; }
nav { display: flex; gap: 1.5rem; }
"""


def page(search, query=None, requested_page=1):
    original = html.escape(query or "")
    body = [f'<form action="/"><input type="search" name="q" aria-label="Поисковый запрос" '
            f'value="{original}" required><button>Найти</button></form>']
    status = 200
    if query is not None:
        try:
            hits, _ = search.find(query)
            current = min(requested_page, max(1, (len(hits) + PAGE_SIZE - 1) // PAGE_SIZE))
            start = (current - 1) * PAGE_SIZE
            body.append(f"<p>Найдено документов: {len(hits)}</p>")
            if hits:
                body.append(f'<ol start="{start + 1}">')
                for doc in hits[start:start + PAGE_SIZE]:
                    title, url = search.records[doc]
                    title = html.escape(title)
                    if url.startswith(("https://", "http://")):
                        title = f'<a href="{html.escape(url)}">{title}</a>'
                    body.append(f"<li>{title}</li>")
                body.append("</ol>")
            navigation = []
            for number, label, exists in (
                (current - 1, "Предыдущие 50", current > 1),
                (current + 1, "Следующие 50", start + PAGE_SIZE < len(hits)),
            ):
                if exists:
                    href = html.escape("?" + urlencode({"q": query, "page": number}))
                    navigation.append(f'<a href="{href}">{label}</a>')
            if navigation:
                body.extend(["<nav>", *navigation, "</nav>"])
        except ValueError as error:
            status = 400
            body.append(f"<p>{html.escape(str(error))}</p>")
    content = ('<!doctype html><html lang="ru"><meta charset="utf-8">'
               '<meta name="viewport" content="width=device-width, initial-scale=1">'
               f'<title>Булев поиск</title><style>{STYLE}</style>'
               '<main><h1>Булев поиск</h1>' + "".join(body) + "</main></html>")
    return status, content.encode("utf-8")


def serve(search, host, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            request = urlsplit(self.path)
            if request.path != "/":
                self.send_error(404)
                return
            params = parse_qs(request.query, keep_blank_values=True)
            query = params.get("q", [None])[0]
            try:
                current = max(1, int(params.get("page", ["1"])[0]))
            except ValueError:
                self.send_error(400)
                return
            status, payload = page(search, query, current)
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer((host, port), Handler) as server:
        print(f"http://{host}:{server.server_port}", flush=True)
        server.serve_forever()


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("ожидается неотрицательное число")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    builder = sub.add_parser("build")
    source = builder.add_mutually_exclusive_group()
    source.add_argument("--corpus", action="append", type=Path)
    source.add_argument("--mongo-uri", metavar="URI")
    builder.add_argument("--mode", choices=("exact", "stem"), default="stem")
    for name in ("search", "serve"):
        sub.add_parser(name)
    sub.choices["search"].add_argument("--limit", type=nonnegative, default=PAGE_SIZE)
    sub.choices["search"].add_argument("--offset", type=nonnegative, default=0)
    sub.choices["serve"].add_argument("--host", default="127.0.0.1")
    sub.choices["serve"].add_argument("--port", type=int, default=8080)
    for name in ("search", "serve"):
        sub.choices[name].add_argument("--prefer-exact", type=Path, metavar="INDEX")
    for command in sub.choices.values():
        command.add_argument("--index", type=Path, default=INDEX)
    args = parser.parse_args()
    if args.command == "build":
        if args.mongo_uri:
            from database import articles, connect, records
            from pymongo.errors import PyMongoError
            try:
                with connect(args.mongo_uri) as client:
                    collection = articles(client)
                    result = build(records(collection), collection.count_documents({}),
                                   args.index, args.mode)
            except PyMongoError as error:
                raise ValueError(str(error)) from error
        else:
            paths = list(docs(args.corpus or [CORPUS]))
            result = build(file_records(paths), len(paths), args.index, args.mode)
        print(json.dumps(result))
        return

    with Search(args.index, args.prefer_exact) as search:
        if args.command == "serve":
            serve(search, args.host, args.port)
            return
        for line in sys.stdin:
            query = line.rstrip("\r\n")
            try:
                result = search.result(query, args.offset, args.limit)
            except ValueError as error:
                result = {"query": query, "error": str(error)}
            print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(str(error))
