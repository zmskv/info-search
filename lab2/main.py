import argparse
import hashlib
import logging
import os
import re
import signal
import sys
import threading
import time
from collections import Counter
from urllib.parse import quote, unquote, urljoin, urlparse
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

import requests
import yaml
from bs4 import BeautifulSoup
from pymongo import ASCENDING, MongoClient, UpdateOne
from pymongo.errors import PyMongoError
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger("crawler")
SAFE = "/:;@!*(),~"  


def normalize(url, base=None):
    """Absolute https URL, no query/fragment, MediaWiki-style path ('_' for spaces, upper-case %XX)."""
    p = urlparse(urljoin(base, url) if base else url)
    path = unquote(p.path).replace(" ", "_")
    return "https://" + p.netloc.lower() + quote(path, safe=SAFE)


def make_session(logic):
    s = requests.Session()
    s.headers["User-Agent"] = logic["user_agent"]
    retry = Retry(total=logic["retry_attempts"], backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504],
                  allowed_methods=["GET"], raise_on_status=False)  
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


class Crawler:
    def __init__(self, cfg, db, session=None, *, source=None, stop=None):
        logic = cfg["logic"]
        src = source if source is not None else (cfg.get("sources") or [cfg["source"]])[0]
        self.name, self.domain = src["name"], src["domain"]
        self.seeds, self.feed = src.get("seeds", []), src.get("rss")
        self.path_prefix = src.get("path_prefix", "/wiki/")
        self.content_selector = src.get("content_selector")
        self.skip = {n.replace(" ", "_") for n in src.get("skip_namespaces", [])}
        self.queue_domain = {"_id": {"$regex": f"^https://{re.escape(self.domain)}/"}}
        self.ua, self.delay, self.timeout = logic["user_agent"], logic["delay_between_requests"], logic["timeout_seconds"]
        self.limit = src.get("max_documents", logic["max_documents"])
        self.max_tries, self.refresh_days = logic["retry_attempts"], logic["refresh_interval_days"]
        self.session = session or make_session(logic)
        self.docs = db[cfg["db"]["collection"]]
        self.queue = db[cfg["db"]["collection"] + "_queue"]
        self.docs.create_index("url", unique=True)
        self.docs.create_index("source")
        self.queue.create_index([("state", ASCENDING), ("tries", ASCENDING), ("added", ASCENDING)])
        self.stop = stop if stop is not None else threading.Event()
        self.stats = Counter()
        self.robots = self.load_robots()
        self.delay = max(self.delay, self.robots.crawl_delay(self.ua) or 0)

    def load_robots(self):
        rp = RobotFileParser()
        try:
            r = self.session.get(f"https://{self.domain}/robots.txt", timeout=self.timeout)
        except requests.RequestException:
            rp.disallow_all = True
            log.warning("%s: robots.txt request failed", self.domain)
            return rp
        if r.status_code == 200:
            rp.parse(r.content.decode("utf-8-sig").splitlines())
        elif r.status_code in (404, 410):
            rp.allow_all = True
        else:
            rp.disallow_all = True
            log.warning("%s: robots.txt returned HTTP %s", self.domain, r.status_code)
        return rp

    def seed_urls(self):
        yield from (normalize(url) for url in self.seeds)
        if self.feed is None or not self.robots.can_fetch(self.ua, self.feed):
            return
        try:
            response = self.session.get(self.feed, timeout=self.timeout)
            response.raise_for_status()
            feed = ElementTree.fromstring(response.content)
        except (requests.RequestException, ElementTree.ParseError) as error:
            log.warning("%s: RSS unavailable: %s", self.name, error)
            return
        for item in feed.findall("./channel/item/link"):
            if item.text:
                yield normalize(item.text.strip(), self.feed)

    def wanted(self, url):
        p = urlparse(url)
        if p.netloc != self.domain or not p.path.startswith(self.path_prefix):
            return False
        ns, colon, _ = unquote(p.path[len(self.path_prefix):]).partition(":")
        return not (colon and ns in self.skip) and self.robots.can_fetch(self.ua, url)

    def enqueue(self, urls):
        now = time.time()
        ops = [UpdateOne({"_id": u}, {"$setOnInsert": {"state": "new", "tries": 0, "refresh": False, "added": now}},
                         upsert=True) for u in set(urls) if self.wanted(u)]
        if ops:
            self.queue.bulk_write(ops, ordered=False)

    def requeue(self):
        """On start: re-check documents older than refresh_interval_days, retry URLs that errored last time."""
        cutoff = int(time.time() - self.refresh_days * 86400)
        self.queue.update_many({**self.queue_domain, "state": "done", "done_at": {"$lt": cutoff}},
                               {"$set": {"state": "new", "tries": 0, "refresh": True}})
        self.queue.update_many({**self.queue_domain, "state": "error"},
                               {"$set": {"state": "new", "tries": 0}})

    def next_item(self):
        flt = {**self.queue_domain, "state": "new"}
        if self.limit and self.docs.count_documents({"source": self.name}, limit=self.limit) >= self.limit:
            flt["refresh"] = True 
        return self.queue.find_one(flt, sort=[("tries", ASCENDING), ("added", ASCENDING)])

    def crawl_one(self, url):
        """Fetch and store one page; returns the queue outcome: done / failed (permanent) / error (retry)."""
        if not self.wanted(url):
            return "failed"
        old = self.docs.find_one({"url": url}, {"html_content": 0})
        headers = {"If-Modified-Since": old["last_modified"]} if old and old.get("last_modified") else {}
        try:
            r = self.session.get(url, headers=headers, timeout=self.timeout)
        except requests.RequestException as e:
            log.warning("error %s: %s", url, e)
            return "error"
        if r.status_code == 304:
            self.docs.update_one({"url": url}, {"$set": {"crawl_timestamp": int(time.time())}})
            self.stats["unchanged"] += 1
            return "done"
        if r.status_code == 429 or r.status_code >= 500:  
            log.warning("HTTP %s %s", r.status_code, url)
            return "error"
        if r.status_code != 200 or "text/html" not in r.headers.get("Content-Type", ""):
            log.warning("skip HTTP %s %s", r.status_code, url)
            return "failed"

        soup = BeautifulSoup(r.text, "html.parser")
        bodies = soup.select(self.content_selector or "#mw-content-text")
        if not bodies and self.content_selector is not None:
            log.warning("%s: article body not found at %s", self.name, url)
            return "failed"
        bodies = bodies or [soup]
        text = " ".join(body.get_text(" ", strip=True) for body in bodies)
        canon = soup.select_one("link[rel=canonical]")
        doc_url = normalize(canon["href"], r.url) if canon else normalize(r.url)
        if doc_url != url:  
            if not self.wanted(doc_url):  
                return "failed"
            old = self.docs.find_one({"url": doc_url}, {"html_content": 0})
            self.queue.update_one({"_id": doc_url}, {"$setOnInsert": {"added": time.time(), "tries": 0, "refresh": False},
                                                     "$set": {"state": "done", "done_at": int(time.time())}}, upsert=True)
        h = hashlib.md5(text.encode()).hexdigest()
        now = int(time.time())
        if old and old["content_hash"] == h:
            self.docs.update_one({"url": doc_url}, {"$set": {"crawl_timestamp": now, "last_modified": r.headers.get("Last-Modified", "")}})
            self.stats["unchanged"] += 1
        else:
            update = {"$set": {
                "url": doc_url, "html_content": r.text, "text": text, "source": self.name, "crawl_timestamp": now,
                "content_hash": h, "title": soup.title.get_text(strip=True) if soup.title else "",
                "content_length": len(r.content), "text_length": len(text), "status_code": 200,
                "last_modified": r.headers.get("Last-Modified", ""),
            }}
            if old: 
                update["$push"] = {"history": {"content_hash": old["content_hash"], "crawl_timestamp": old["crawl_timestamp"]}}
            self.docs.update_one({"url": doc_url}, update, upsert=True)
            self.stats["updated" if old else "new"] += 1
            log.info("%s %s", "updated" if old else "new", doc_url)
        self.enqueue(normalize(a["href"], doc_url) for body in bodies for a in body.select("a[href]"))
        return "done"

    def finish(self, item, outcome):
        if outcome == "error":
            tries = item["tries"] + 1
            self.queue.update_one({"_id": item["_id"]}, {"$set": {"tries": tries, "state": "error" if tries >= self.max_tries else "new"}})
        else:
            self.queue.update_one({"_id": item["_id"]}, {"$set": {"state": outcome, "refresh": False, "done_at": int(time.time())}})
        self.stats[outcome] += 1

    def run(self):
        self.requeue()
        self.enqueue(self.seed_urls())
        n = 0
        while not self.stop.is_set():
            item = self.next_item()
            if not item:
                break
            self.finish(item, self.crawl_one(item["_id"]))
            n += 1
            if n % 50 == 0:
                remaining = self.queue.count_documents({**self.queue_domain, "state": "new"})
                log.info("%s: progress %s, queue=%d", self.name, dict(self.stats), remaining)
            self.stop.wait(self.delay)  # returns at once if Ctrl+C was pressed
        log.info("%s: %s", self.name, dict(self.stats))


def stats(db, cfg):
    docs = db[cfg["db"]["collection"]]
    queue = db[cfg["db"]["collection"] + "_queue"]
    t = next(docs.aggregate([{"$group": {"_id": None, "n": {"$sum": 1}, "raw": {"$sum": "$content_length"},
                                         "text": {"$sum": "$text_length"}}}]), {"n": 0, "raw": 0, "text": 0})
    n = max(t["n"], 1)
    print(f"docs={t['n']}  raw={t['raw']/1e6:.1f} MB  text={t['text']/1e6:.1f} MB")
    print(f"avg doc={t['raw']/n/1e3:.1f} KB  avg text={t['text']/n/1e3:.1f} KB")
    by_source = docs.aggregate([{"$group": {"_id": "$source", "n": {"$sum": 1}}}, {"$sort": {"_id": 1}}])
    print("sources:", {row["_id"]: row["n"] for row in by_source})
    print("queue:", {d["_id"]: d["n"] for d in queue.aggregate([{"$group": {"_id": "$state", "n": {"$sum": 1}}}])})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--stats", action="store_true", help="показать статистику базы и число документов по источникам")
    a = ap.parse_args()
    with open(a.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    lg = cfg.get("logging", {})
    handlers = [logging.StreamHandler()] + ([logging.FileHandler(lg["file"], encoding="utf-8")] if lg.get("file") else [])
    logging.basicConfig(level=lg.get("level", "INFO"), format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    d = cfg["db"]
    host = os.environ.get("LAB2_MONGO_HOST", d["host"])
    db = MongoClient(host, d["port"], serverSelectionTimeoutMS=5000)[d["database"]]
    if a.stats:
        try:
            stats(db, cfg)
        except PyMongoError as error:
            ap.exit(1, f"{error}\n")
        sys.exit()
    stop = threading.Event()

    def on_signal(sig, frame):  
        log.info("stopping after the current page (signal again to kill)")
        stop.set()
        signal.signal(sig, signal.SIG_DFL)

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, on_signal)
    for source in cfg.get("sources") or [cfg["source"]]:
        if stop.is_set():
            break
        Crawler(cfg, db, source=source, stop=stop).run()
