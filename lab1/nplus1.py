"""Collect news from the N + 1 sitemap and public article pages."""

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


BASE = "https://nplus1.ru"
USER_AGENT = "info-search-lab1/1.0 (student corpus; zmskvxd@gmail.com)"
NEWS_PATH = re.compile(r"/news/(\d{4})/(\d{2})/(\d{2})/[^/]+/?")
WORKER = threading.local()


def session():
    if not hasattr(WORKER, "session"):
        client = requests.Session()
        client.headers["User-Agent"] = USER_AGENT
        retry = Retry(total=4, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
        client.mount("https://", HTTPAdapter(max_retries=retry))
        WORKER.session = client
    return WORKER.session


def fetch(url):
    response = session().get(url, timeout=(10, 30))
    response.raise_for_status()
    return response


def article_url(url):
    address = urlsplit(url)
    if address.netloc == "nplus1.ru" and NEWS_PATH.fullmatch(address.path):
        return BASE + address.path.rstrip("/")
    return None


def sitemap_urls(robots):
    index = BASE + "/sitemap.xml"
    if not robots.can_fetch(USER_AGENT, index):
        raise ValueError(f"Загрузка {index} запрещена в robots.txt")
    maps = ElementTree.fromstring(fetch(index).content)
    for location in maps.findall(".//{*}loc"):
        url = location.text.strip()
        if not url.startswith(BASE + "/material-sitemap-news-") or not robots.can_fetch(USER_AGENT, url):
            continue
        pages = ElementTree.fromstring(fetch(url).content)
        for item in pages.findall(".//{*}loc"):
            link = article_url(item.text.strip())
            if link and robots.can_fetch(USER_AGENT, link):
                yield link


def article_text(soup):
    blocks = soup.select(".n1_material:not([id]) :is(p, h2, h3, li)")
    return "\n".join(block.get_text(" ", strip=True) for block in blocks).strip()


def download(url, robots, min_chars):
    try:
        response = fetch(url)
    except requests.HTTPError as error:
        if error.response.status_code in (404, 410):
            return None
        raise
    soup = BeautifulSoup(response.content, "html.parser")
    if soup.title is None:
        return None
    canonical = soup.select_one("link[rel=canonical][href]")
    link = article_url(urljoin(response.url, canonical["href"]) if canonical else response.url)
    if link is None or not robots.can_fetch(USER_AGENT, link):
        return None
    text = article_text(soup)
    if len(text) < min_chars:
        return None
    date = NEWS_PATH.fullmatch(urlsplit(link).path)
    return response.content, {
        "url": link, "source": "nplus1", "title": soup.title.get_text(" ", strip=True),
        "text": text, "n_chars": len(text), "n_words": len(text.split()),
        "date": "-".join(date.groups()), "fetched_at": int(time.time()),
    }


def text_hash(text):
    return sha256(" ".join(text.split()).encode("utf-8")).digest()


def collect(out, limit, workers, min_chars):
    folder = out / "nplus1"
    folder.mkdir(parents=True, exist_ok=True)
    existing = [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob("*.json")]
    seen_urls = {doc["url"] for doc in existing}
    seen_text = {text_hash(doc["text"]) for doc in existing}
    count = len(existing)
    print(f"nplus1={count}/{limit}", flush=True)
    if count >= limit:
        return count

    robots = RobotFileParser()
    robots.parse(fetch(BASE + "/robots.txt").text.splitlines())
    delay = robots.crawl_delay(USER_AGENT)
    urls = dict.fromkeys(sitemap_urls(robots))
    pending = (url for url in urls if url not in seen_urls)
    print(f"nplus1: {len(urls)} URL в карте новостей", flush=True)

    def get_article(url):
        result = download(url, robots, min_chars)
        if delay:
            time.sleep(delay)
        return result

    with TemporaryDirectory(dir=folder) as temp, ThreadPoolExecutor(1 if delay else workers) as pool:
        raw_file, json_file = Path(temp) / "article.html", Path(temp) / "article.json"
        while count < limit:
            batch = list(islice(pending, min(80, limit - count)))
            if not batch:
                raise ValueError(f"В архиве осталось только {count} подходящих документов из {limit}")
            for article in pool.map(get_article, batch):
                if article is None:
                    continue
                html, data = article
                digest = text_hash(data["text"])
                if data["url"] in seen_urls or digest in seen_text:
                    continue
                key = "nplus1-" + sha256(data["url"].encode("utf-8")).hexdigest()
                raw_file.write_bytes(html)
                json_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                raw_file.replace(folder / f"{key}.html")
                json_file.replace(folder / f"{key}.json")
                seen_urls.add(data["url"])
                seen_text.add(digest)
                count += 1
                if count % 250 == 0:
                    print(f"nplus1={count}/{limit}", flush=True)
    return count
