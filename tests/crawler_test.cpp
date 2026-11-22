#include "support.hpp"

namespace tests {
namespace {

// ЛР 1. Добыча корпуса документов
void corpus(std::string_view test, Scope &module) {
    if (test == "lab1.extract_html") {
        auto html = string("<h2>Раздел</h2><div class='navbox'><p>меню</p></div>"
                           "<p>Основной <b>текст</b><sup class='reference'>[1]</sup></p>"
                           "<table><tr><td><p>ячейка</p></td></tr></table><ul><li>Пункт</li></ul>");
        equals(module.get("extract_text").call({html}), string("Раздел\nОсновной текст\nПункт"));
    } else if (test == "lab1.api_retry") {
        module.exec(R"PY(
from unittest.mock import patch
delays = []
session = fixtures.ApiSession([
    fixtures.Response(429, headers={"Retry-After": "2"}),
    fixtures.Response(503),
    fixtures.Response(200, payload={"query": {"random": [{"id": 7, "title": "Вход"}]}}),
])
with patch.object(time, "sleep", side_effect=delays.append):
    result = random_pages(5)
)PY");
        equals_json(module.eval("list(result[0])"), R"([7,"Вход"])");
        equals_json(module.get("delays"), "[2, 10]");
        require(module.eval("len(session.calls)").integer() == 3, "Expected three requests");
        equals(module.eval("session.calls[-1]['rnlimit']"), integer(5));
        equals(module.eval("session.calls[-1]['rnfilterredir']"), string("nonredirects"));
    } else if (test == "lab1.save_documents") {
        Temporary tmp;
        const std::string body = std::string(1100, 'a') + " Пример";
        const std::string html = "<h2>Раздел</h2><p>" + body + "</p>";
        module.set("folder_name", string(tmp.path().string()));
        module.set("long_html", string(html));
        module.exec(R"PY(
calls = []
def get_article(**params):
    pageid = params["pageid"]
    calls.append(pageid)
    return {"parse": {"text": long_html if pageid == 7 else "<p>Мало</p>"}}
api = get_article
folder = Path(folder_name)
saved = download((7, "Статья"), folder)
duplicate = download((7, "Статья"), folder)
short = download((9, "Короткая"), folder)
)PY");
        require(module.get("saved").truth(), "Article was not saved");
        require(!module.get("duplicate").truth() && !module.get("short").truth(),
                "Duplicate or stub was saved");
        equals_json(module.get("calls"), "[7, 9]");
        require(!fs::exists(tmp.path() / "9.json"), "Stub was written");
        require(read(tmp.path() / "7.html") == html, "Raw HTML changed");
        Value record = json(read(tmp.path() / "7.json"));
        equals(record.get("url"), string("https://ru.wikipedia.org/?curid=7"));
        equals(record.get("title"), string("Статья"));
        equals(record.get("text"), string("Раздел\n" + body));
        equals(record.get("n_words"), integer(3));
        require(record.get("fetched_at").integer() > 0, "Missing timestamp");
    } else {
        require(false, "Unknown lab 1 test");
    }
}

// ЛР 2. Поисковый робот
void robot(std::string_view test, Scope &module) {
    module.exec(R"PY(
import mongomock
base = "https://ru.wikinews.org/wiki/"
cfg = {
    "db": {"collection": "documents"},
    "logic": {"user_agent": "test", "delay_between_requests": 0, "max_documents": 0,
              "refresh_interval_days": 7, "retry_attempts": 2, "timeout_seconds": 1},
    "source": {"name": "Wikinews", "domain": "ru.wikinews.org",
               "seeds": [base + "A"], "skip_namespaces": ["Категория"]},
}
def article(title, body, links=()):
    return fixtures.page(normalize(base + title), title, body, links)
pages = {
    base + "A": article("A", "alpha", ["/wiki/B", "/wiki/C#frag", "/wiki/Категория:X",
                                     "https://example.org/wiki/Z", "/w/index.php?title=A&action=edit",
                                     "mailto:a@b.c"]),
    base + "B": article("B", "beta", ["/wiki/A", "/wiki/Foo:_headline_with_colon"]),
    base + "C": article("C", "gamma"),
    base + "Foo:_headline_with_colon": article("Foo:_headline_with_colon", "delta"),
}
db = mongomock.MongoClient().db
fake = fixtures.WikiSession(pages)
def run():
    Crawler(cfg, db, fake).run()
)PY");
    if (test == "lab2.dedup_and_filters") {
        module.exec("run()");
        equals_json(module.eval("sorted(row['title'] for row in db.documents.find())"),
                    R"(["A","B","C","Foo:_headline_with_colon"])");
        equals_json(module.eval("sorted(fake.hits.values())"), "[1,1,1,1]");
        auto a = module.eval("db.documents.find_one({'title': 'A'})");
        equals(a.get("source"), string("Wikinews"));
        equals(a.get("url"), string("https://ru.wikinews.org/wiki/A"));
        contains(a.get("html_content").text(), "alpha");
        require(a.get("crawl_timestamp").integer() > 0, "Missing crawl timestamp");
    } else if (test == "lab2.redirect_filter") {
        module.exec(R"PY(
pages[base + "A"] = article("A", "alpha", ["/wiki/R"])
pages[base + "R"] = article("Категория:X", "cat")
run()
)PY");
        equals_json(module.eval("[row['title'] for row in db.documents.find()]"), R"(["A"])");
        equals(module.eval("db.documents_queue.find_one({'_id': base + 'R'})['state']"),
               string("failed"));
    } else if (test == "lab2.resume_queue") {
        module.exec(R"PY(
crawler = Crawler(cfg, db, fake)
fake.on_get = lambda: crawler.stop.set() if len(fake.hits) == 2 else None
crawler.run()
)PY");
        equals(module.eval("db.documents.count_documents({})"), integer(2));
        module.exec("fake.on_get = None\nrun()");
        equals(module.eval("db.documents.count_documents({})"), integer(4));
        equals_json(module.eval("sorted(fake.hits.values())"), "[1,1,1,1]");
    } else if (test == "lab2.refresh_changes") {
        module.exec(R"PY(
run()
cfg["logic"]["refresh_interval_days"] = -1
pages[base + "C"] = article("C", "gamma CHANGED")
run()
)PY");
        equals(module.eval("db.documents.count_documents({})"), integer(4));
        equals_json(module.eval("sorted(fake.hits.values())"), "[2,2,2,2]");
        auto c = module.eval("db.documents.find_one({'title': 'C'})");
        require(c.get("history").size() == 1, "Changed article has incorrect history");
        contains(c.get("html_content").text(), "gamma CHANGED");
        require(!module.eval("'history' in db.documents.find_one({'title': 'B'})").truth(),
                "Unchanged article acquired a history entry");
    } else if (test == "lab2.http_retries") {
        module.exec(R"PY(
pages[base + "A"] = article("A", "alpha", ["/wiki/B", "/wiki/C", "/wiki/D"])
pages[base + "B"] = 404
pages[base + "C"] = 503
pages[base + "D"] = requests.ConnectionError("offline")
run()
)PY");
        equals_json(module.eval("{r['_id'].rsplit('/', 1)[1]: r['state'] for r in db.documents_queue.find()}"),
                    R"({"A":"done","B":"failed","C":"error","D":"error"})");
        equals(module.eval("fake.hits[base + 'B']"), integer(1));
        equals(module.eval("fake.hits[base + 'C']"), integer(2));
        equals(module.eval("fake.hits[base + 'D']"), integer(2));
        equals(module.eval("db.documents.count_documents({})"), integer(1));
    } else {
        require(false, "Unknown lab 2 test");
    }
}
}  // namespace

void crawler(std::string_view test) {
    bool first = test.substr(0, 5) == "lab1.";
    Scope module(repository / (first ? "lab1/main.py" : "lab2/main.py"));
    Scope fixtures(repository / "tests/crawler_fixtures.py");
    module.set("fixtures", fixtures.get("fixtures"));
    if (first) corpus(test, module);
    else robot(test, module);
}
}  // namespace tests
