#include "support.hpp"

#include <array>
#include <iomanip>
#include <sstream>

namespace tests {
namespace {

const std::string &main_script() {
    static const auto path = (repository / "lab7-8/main.py").string();
    return path;
}

void document(const fs::path &path, std::string_view title, std::string_view url,
              std::string_view text) {
    Scope record;
    record.set("title", string(title));
    record.set("url", string(url));
    record.set("text", string(text));
    write(path, encode(record.eval("{'title': title, 'url': url, 'text': text}")));
}

Value build(const fs::path &directory, const fs::path &corpus, const fs::path &index,
            std::string mode = "exact") {
    auto run = python(directory, {main_script(), "build", "--mode", mode,
                                 "--corpus", corpus.string(), "--index", index.string()});
    run.success();
    return json(run.out);
}

struct Fixture {
    Temporary temp;
    const fs::path corpus = temp.path() / "corpus";
    const fs::path index = temp.path() / "test.idx";

    Fixture() {
        fs::create_directory(corpus);
        const std::array<std::array<std::string_view, 3>, 7> records{{
            {"Раз & <два>", "https://example.org/one?a=1&b=2", "Новый город маяк"},
            {"Второй", "https://example.org/two", "город новый мост"},
            {"Третий", "", "новый красивый город мост"},
            {"Четвёртый", "", "город город ёлка юлия"},
            {"Без слов", "", ""},
            {"Новый", "", "новый"},
            {"Город", "", "город"},
        }};
        for (std::size_t i = 0; i < records.size(); ++i) {
            const auto &[title, url, body] = records[i];
            document(file(i), title, url, body);
        }
        for (std::size_t i = records.size(); i < 60; ++i) {
            document(file(i), "Документ " + std::to_string(i), "", "массовый");
        }
    }

    fs::path file(std::size_t index) const {
        std::ostringstream name;
        name << std::setw(3) << std::setfill('0') << index << ".json";
        return corpus / name.str();
    }

    std::vector<Value> query(std::string_view text, fs::path override = {}, fs::path exact = {}) {
        const auto &source = override.empty() ? index : override;
        std::vector args{main_script(), std::string("search"), std::string("--index"), source.string(),
                         std::string("--limit"), std::string("60")};
        if (!exact.empty()) args.insert(args.end(), {"--prefer-exact", exact.string()});
        auto run = python(temp.path(), args, text);
        run.success();
        std::istringstream stream(run.out);
        std::vector<Value> result;
        for (std::string line; std::getline(stream, line);) result.emplace_back(json(line));
        return result;
    }
};

void expect_ids(const Value &result, const std::vector<int> &expected) {
    require(result.get("total").integer() == static_cast<long>(expected.size()), "Incorrect total");
    auto ids = result.get("results");
    require(ids.size() == expected.size(), "Incorrect number of result rows");
    for (std::size_t i = 0; i < ids.size(); ++i) {
        require(ids.get(i).get("doc_id").integer() == expected[i], "Incorrect document ID or order");
    }
}

void queries(Fixture &fixture, std::string_view input,
             std::initializer_list<std::vector<int>> expected) {
    auto results = fixture.query(input);
    require(results.size() == expected.size(), "Incorrect number of responses");
    std::size_t i = 0;
    for (const auto &ids : expected) expect_ids(results[i++], ids);
}

std::size_t occurrences(std::string_view haystack, std::string_view needle) {
    std::size_t count = 0;
    for (std::size_t pos = haystack.find(needle); pos != haystack.npos;
         pos = haystack.find(needle, pos + needle.size())) {
        ++count;
    }
    return count;
}

void web(Fixture &fixture) {
    Temporary server_files;
    Process server(server_files.path(), {interpreter, "-B", main_script(), "serve",
                                        "--port", "0", "--index", fixture.index.string()});
    auto url = server.first_line() + "/";
    auto get = [&](std::initializer_list<std::string> parameters) {
        std::vector<std::string> args{"curl", "--noproxy", "*", "--max-time", "5",
                                      "--silent", "--show-error", "--include", "--get", url};
        for (const auto &parameter : parameters)
            args.insert(args.end(), {"--data-urlencode", parameter});
        auto run = Process(fixture.temp.path(), args).wait();
        run.success();
        contains(run.out, "Content-Type: text/html; charset=utf-8");
        return run.out;
    };
    contains(get({}), "name=\"q\"");
    const auto escaped = get({"q=маяк"});
    contains(escaped, "Раз &amp; &lt;два&gt;");
    contains(escaped, "a=1&amp;b=2");
    const auto first = get({"q=массовый"});
    require(occurrences(first, "<li>") == 50, "First page size");
    contains(first, "Следующие 50");
    const auto second = get({"q=массовый", "page=2"});
    require(occurrences(second, "<li>") == 3, "Second page size");
    contains(second, "Предыдущие 50");
    contains(get({"q=(маяк"}), " 400 Bad Request");
}
}  // namespace

void search_cli(std::string_view test) {
    Fixture fixture;
    const auto &temp = fixture.temp.path();
    const auto &index = fixture.index;
    const auto stats = build(temp, fixture.corpus, index);
    // ЛР 7. Булев индекс
    if (test == "lab7.catalog_and_counts") {
        require(stats.get("documents").integer() == 60 && stats.get("positions").integer() == 69 &&
                stats.get("pairs").integer() == 68, "Wrong corpus counts");
        require(read(index).substr(0, 8) == std::string("MAIIR01\0", 8), "Unexpected index version");
        auto row = fixture.query("маяк\n").at(0).get("results").get(std::size_t{0});
        equals(row.get("title"), string("Раз & <два>"));
        equals(row.get("url"), string("https://example.org/one?a=1&b=2"));
    } else if (test == "lab7.rejected_corrupt_index") {
        auto data = read(index);
        data.pop_back();
        const fs::path truncated = temp / "truncated.idx";
        write(truncated, data);
        auto run = python(temp, {main_script(), "search", "--index", truncated.string()}, "маяк\n");
        require(run.status != 0, "Truncated index was accepted");
        contains(run.err, "invalid dictionary entry");
    } else if (test == "lab7.atomic_index_build") {
        const fs::path invalid = temp / "invalid";
        fs::create_directory(invalid);
        write(invalid / "broken.json", "{}");
        const auto before = read(index);
        auto run = python(temp, {main_script(), "build", "--corpus", invalid.string(),
                                 "--index", index.string()});
        require(run.status != 0, "Malformed input was accepted");
        require(read(index) == before, "Index changed after a failed build");
    } else if (test == "lab7.empty_catalog") {
        const fs::path empty = temp / "empty";
        const fs::path empty_index = temp / "empty.idx";
        fs::create_directory(empty);
        equals(build(temp, empty, empty_index).get("documents"), integer(0));
        expect_ids(fixture.query("!маяк\n", empty_index).at(0), {});
    } else if (test == "lab8.boolean_and_precedence") {
        // ЛР 8. Булев поиск
        queries(fixture, "новый && город && мост\nновый  город !мост\nмаяк OR город AND мост\n"
                         "(маяк || город) AND мост\nNOT NOT маяк OR маяк\n",
                {{1,2}, {0}, {0,1,2}, {1,2}, {0}});
    } else if (test == "lab8.unknown_and_complement") {
        std::vector<int> all;
        for (int i = 0; i < 60; ++i) all.push_back(i);
        queries(fixture, "неологизм\n!неологизм\n!несуществующее && !новый && !город && !массовый\n",
                {{}, all, {4}});
    } else if (test == "lab8.phrase_boundary") {
        queries(fixture, "\"новый город\"\n«город новый»\n\"город город\" || маяк\n"
                         "\"новый город город\"\n\"новый город\" && !маяк\n",
                {{0}, {1}, {0,3}, {}, {}});
    } else if (test == "lab8.normalization_modes") {
        queries(fixture, "ЁЛКА\nгорода\n", {{3}, {}});
        const fs::path stem = temp / "stem.idx";
        build(temp, fixture.corpus, stem, "stem");
        expect_ids(fixture.query("города\n", stem).at(0), {0,1,2,3,6});
    } else if (test == "lab8.exact_forms_priority") {
        const fs::path priority = temp / "priority";
        fs::create_directory(priority);
        document(priority / "1.json", "Первый", "", "города");
        document(priority / "2.json", "Второй", "", "город");
        document(priority / "3.json", "Третий", "", "городу");
        const fs::path stem = temp / "stem.idx", exact = temp / "exact.idx";
        build(temp, priority, stem, "stem");
        build(temp, priority, exact);
        auto hits = fixture.query("город\n!город\n", stem, exact);
        expect_ids(hits.at(0), {1,0,2});
        expect_ids(hits.at(1), {});
    } else if (test == "lab8.recover_after_syntax_error") {
        auto hits = fixture.query("\n(маяк\nмаяк)\nмаяк &&\n\"\"\n\"город\nмаяк || || мост\n" +
                                  std::string(150, '!') + "маяк\nмаяк\n");
        require(hits.size() == 9, "A failed request broke the stream");
        for (std::size_t i = 0; i + 1 < hits.size(); ++i)
            require(PyDict_GetItemString(hits[i].raw(), "error") != nullptr, "Missing error response");
        expect_ids(hits.back(), {0});
    } else if (test == "lab8.http_form_and_pages") {
        web(fixture);
    } else {
        require(false, "Unknown CLI test");
    }
}
}  // namespace tests
