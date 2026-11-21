"""Import and inspect the course corpus through the MongoDB query router."""

import argparse
import json
import os
from pathlib import Path

URI = os.environ.get("MAI_MONGO_URI", "mongodb://127.0.0.1:27118")
DB_NAME = "mai_ir"
COLLECTION = "articles"


def connect(uri):
    try:
        from pymongo import MongoClient
    except ImportError as error:
        raise ValueError("Установите PyMongo из lab7-8/mongo/requirements.txt") from error
    return MongoClient(uri, serverSelectionTimeoutMS=5000)


def articles(client):
    return client[DB_NAME][COLLECTION]


def records(collection, fields=None):
    return collection.find({}, fields).sort("_id", 1).batch_size(128)


def import_corpus(client, folders):
    from pymongo import ReplaceOne

    hello = client.admin.command("hello")
    if hello.get("msg") != "isdbgrid":
        raise ValueError("Подключение должно идти через mongos")
    db_collection = articles(client)
    shards = client.admin.command("listShards")["shards"]
    shard_collection = client.config.collections.find_one({"_id": db_collection.full_name})
    if len(shards) < 2 or not shard_collection:
        raise ValueError("Коллекция должна быть шардирована между двумя узлами")

    paths = []
    for folder in folders:
        if not folder.is_dir():
            raise ValueError(f"Папка корпуса не найдена: {folder}")
        paths.extend(sorted(folder.glob("*.json")))
    ids = {path.stem for path in paths}
    if not paths or len(ids) != len(paths):
        raise ValueError("Нужен непустой корпус с уникальными именами файлов")

    existing = {row["_id"] for row in db_collection.find({}, {"_id": 1})}
    if not existing <= ids:
        raise ValueError("База уже содержит записи другого корпуса")

    pending = []
    for path in paths:
        row = json.loads(path.read_text(encoding="utf-8"))
        record = {
            "_id": path.stem, "title": row["title"], "text": row["text"],
            "url": row.get("url", ""), "source_id": str(row.get("source_pageid") or path.stem),
        }
        pending.append(ReplaceOne({"_id": path.stem}, record, upsert=True))
        if len(pending) == 128:
            db_collection.bulk_write(pending, ordered=False)
            pending.clear()
    if pending:
        db_collection.bulk_write(pending, ordered=False)
    db_collection.create_index([("text", "text")], default_language="none", name="article_text")
    result = inspect(client)
    if result["documents"] != len(paths):
        raise ValueError("Число загруженных документов не совпадает с корпусом")
    return result


def inspect(client):
    collection = articles(client)
    counts = dict(sorted((row["shard"], row["count"])
                         for row in collection.aggregate([{"$collStats": {"count": {}}}])))
    return {
        "version": client.server_info()["version"], "collection": collection.full_name,
        "documents": collection.count_documents({}),
        "shard_key": client.config.collections.find_one({"_id": collection.full_name})["key"],
        "shards": counts,
    }


def main():
    from pymongo.errors import PyMongoError

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default=URI)
    sub = parser.add_subparsers(dest="command", required=True)
    loader = sub.add_parser("import")
    loader.add_argument("--corpus", type=Path, required=True, action="append")
    sub.add_parser("stats")
    args = parser.parse_args()
    try:
        with connect(args.uri) as client:
            result = import_corpus(client, args.corpus) if args.command == "import" else inspect(client)
    except (OSError, ValueError, KeyError, PyMongoError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
