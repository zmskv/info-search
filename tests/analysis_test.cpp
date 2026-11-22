#include "support.hpp"

#include <array>
#include <cmath>
#include <utility>

namespace tests {
namespace {

// ЛР 3. Токенизация
void tokenizer(std::string_view test) {
    Scope module(repository / "lab3/main.py");
    auto tokenize = module.get("tokenize");
    if (test == "lab3.tokens") {
        const std::pair<std::string_view, std::string_view> cases[] = {
            {"Привет, мир! (тест)", R"(["привет","мир","тест"])"},
            {"Он ушёл", R"(["он","ушел"])"},
            {"Лин Гла́у", R"(["лин","глау"])"},
            {"северо-запад, Ростов-на-Дону, кто-то", R"(["северо-запад","ростов-на-дону","кто-то"])"},
            {"Это — тире, а это - дефис", R"(["это","тире","а","это","дефис"])"},
            {"1990-2000", R"(["1990","2000"])"},
            {"1990-е, F-16, 3D", R"(["1990-е","f-16","3d"])"},
            {"3,14 и 12.03.2020 в 10:30", R"(["3,14","и","12.03.2020","в","10:30"])"},
            {"10 000 экз.", R"(["10 000","экз."])"},
            {"в 2020 2021", R"(["в","2020","2021"])"},
            {"в 1990 г. Он", R"(["в","1990","г.","он"])"},
            {"XX в. н. э.", R"(["xx","в.","н.э."])"},
            {"т. е. и т.д.", R"(["т.е.","и","т.д."])"},
            {"А.С. Пушкин, А. С. Пушкин", R"(["а.с.","пушкин","а.с.","пушкин"])"},
            {"Пётр I. Он", R"(["петр","i","он"])"},
            {"Гусь-Хрустальный р-н", R"(["гусь-хрустальный","р-н"])"},
            {"O'Neil и don’t", R"(["o'neil","и","don’t"])"},
            {"см. https://doi.org/10.1/x. И a@b.ru", R"(["см.","https://doi.org/10.1/x","и","a@b.ru"])"},
        };
        for (const auto &[text, expected] : cases) {
            module.set("sample", string(text));
            equals_json(module.eval("[word for kind, word in tokenize(sample)]"), expected);
        }
    } else if (test == "lab3.options") {
        equals_json(module.eval("[t for _,t in tokenize('Ростов-на-Дону', split_compounds=True)]"),
                    R"(["ростов","на","дону"])");
        equals_json(module.eval("[t for _,t in tokenize('Привет, мир', lower=False)]"),
                    R"(["Привет","мир"])");
        equals_json(module.eval("[t for _,t in tokenize('Привет, мир.', punct=True)]"),
                    R"(["привет",",","мир","."])");
        equals_json(module.eval("[k for k,_ in tokenize('1,5 кг. и т.д.')]"),
                    R"(["number","abbr","word","abbr"])");
        equals_json(tokenize.call({string("")}), "[]");
    } else {
        require(false, "Unknown lab 3 test");
    }
}

// ЛР 4. Стемминг
void stemmer(std::string_view test) {
    const std::string script = (repository / "lab4/stemmer.py").string();
    Temporary tmp;
    std::string_view input;
    std::string_view expected;
    if (test == "lab4.nouns") {
        input = "Берёза берёзы берёзой\nкорабль корабли кораблями\n";
        expected = "берез берез берез\nкорабл корабл корабл\n";
    } else if (test == "lab4.verbs") {
        input = "улыбалась улыбались\nделавшись делав\nделаю делали\n";
        expected = "улыба улыба\nдела дела\nдела дела\n";
    } else if (test == "lab4.mixed_tokens") {
        input = "F-16 3,14 email@example.ru северо-запад Julia\n";
        expected = "f-16 3,14 email@example.ru северо-запад julia\n";
    } else if (test == "lab4.stemmer_limits") {
        input = "сталь стали\nшёл идти\n";
        expected = "стал стал\nшел идт\n";
    } else {
        require(false, "Unknown lab 4 test");
    }
    auto run = python(tmp.path(), {script}, input);
    run.success();
    require(run.out == expected, "Unexpected stems: " + run.out);
}

// ЛР 5. Закон Ципфа
void zipf(std::string_view test) {
    Temporary tmp;
    const fs::path corpus = tmp.path() / "corpus";
    const fs::path csv = tmp.path() / "data.csv";
    fs::create_directory(corpus);
    const std::string script = (repository / "lab5/main.py").string();
    if (test == "lab5.ranks_and_frequencies") {
        write(corpus / "1.json", R"({"text":"Ёлка елка дерево"})");
        write(corpus / "2.json", R"({"text":"ель дерево ель чай"})");
        auto run = python(tmp.path(), {script, "--corpus", corpus.string(), "--csv", csv.string()});
        run.success();
        auto stats = json(run.out);
        require(stats.get("documents").integer() == 2 && stats.get("tokens").integer() == 7 &&
                stats.get("terms").integer() == 4 && stats.get("hapax").integer() == 1,
                "Incorrect corpus statistics");
        require(read(csv) == "rank,term,frequency,zipf\r\n1,дерево,2,2.0\r\n"
                             "2,елка,2,1.0\r\n3,ель,2,0.6666666666666666\r\n4,чай,1,0.5\r\n",
                "Incorrect rank order or Zipf frequencies");
    } else if (test == "lab5.empty_corpus") {
        auto run = python(tmp.path(), {script, "--corpus", corpus.string()});
        require(run.status != 0, "Empty corpus was accepted");
        contains(run.err, "не содержит токенов");
    } else {
        require(false, "Unknown lab 5 test");
    }
}

constexpr std::array systems{"boolean_prefer_exact", "mongo_text", "title_cosine",
                             "boolean_exact", "boolean_stem"};

Value evaluate_fixture(const fs::path &tmp, const std::string &script,
                       std::string_view ranking, std::string_view candidates,
                       std::string_view labels) {
    const fs::path pool = tmp / "pool.json";
    const fs::path qrels = tmp / "qrels.tsv";
    std::string runs;
    for (std::string_view system : systems) {
        if (!runs.empty()) runs += ',';
        runs += "\"" + std::string(system) + "\":" + std::string(ranking);
    }
    write(pool, R"({"documents":3,"queries":[{"id":"01","query":"запрос","runs":{)"
                + runs + "},\"candidates\":" + std::string(candidates) + "}]}");
    write(qrels, "qid\tdoc\tgrade\n" + std::string(labels));
    auto run = python(tmp, {script, "score", "--pool", pool.string(), "--qrels", qrels.string()});
    run.success();
    return json(run.out).get("mean").get(systems.front());
}

void close_to(const Value &actual, double expected, std::string_view metric) {
    require(std::abs(actual.number() - expected) < 1e-12, metric);
}

// ЛР 6. Оценка качества поиска
void metrics(std::string_view test) {
    Temporary tmp;
    const std::string script = (repository / "lab6/evaluate.py").string();
    if (test == "lab6.known_ranking") {
        auto result = evaluate_fixture(tmp.path(), script, R"(["a","b","c"])",
             R"({"a":"A","b":"B","c":"C"})", "01\ta\t1\n01\tb\t3\n01\tc\t2\n").get("3");
        const double dcg = 1 + 7 / std::log2(3) + 3.0 / 2;
        close_to(result.get("P"), 2.0 / 3, "P@3");
        close_to(result.get("DCG"), dcg, "DCG@3");
        close_to(result.get("NDCG"), dcg / (7 + 3 / std::log2(3) + 1.0 / 2), "NDCG@3");
        close_to(result.get("ERR"), 1.0 / 8 + 7.0 / 8 * 7 / 8 / 2 + 7.0 / 8 * 1 / 8 * 3 / 8 / 3, "ERR@3");
    } else if (test == "lab6.empty_and_short_ranking") {
        auto empty = evaluate_fixture(tmp.path(), script, "[]", R"({"a":"A"})", "01\ta\t0\n");
        equals_json(empty.get("5"), R"({"P":0,"DCG":0,"NDCG":0,"ERR":0})");
        auto short_run = evaluate_fixture(tmp.path(), script, R"(["a"])", R"({"a":"A"})", "01\ta\t3\n");
        close_to(short_run.get("5").get("P"), 0.2, "Precision denominator changed");
    } else if (test == "lab6.full_pool") {
        auto run = python(tmp.path(), {script, "score"});
        run.success();
        auto result = json(run.out);
        require(result.get("documents").integer() == 30000 && result.get("queries").integer() == 30 &&
                result.get("per_query").size() == 30 && result.get("judgments").integer() > 250,
                "Incorrect size of the evaluation pool");
        for (auto system : systems) {
            for (auto cutoff : {"1", "3", "5"}) {
                double v = result.get("mean").get(system).get(cutoff).get("NDCG").number();
                require(v >= 0 && v <= 1, "NDCG outside [0, 1]");
            }
        }
        equals(result, json(read(repository / "lab6/metrics.json")));
    } else if (test == "lab6.missing_judgment") {
        const auto qrels = tmp.path() / "missing.tsv";
        write(qrels, "qid\tdoc\tgrade\n");
        auto run = python(tmp.path(), {script, "score", "--qrels", qrels.string()});
        require(run.status != 0, "Incomplete annotations were accepted");
        contains(run.err, "Расхождения пула и разметки");
    } else {
        require(false, "Unknown lab 6 test");
    }
}
}  // namespace

void analysis(std::string_view test) {
    if (test.substr(0, 5) == "lab3.") tokenizer(test);
    else if (test.substr(0, 5) == "lab4.") stemmer(test);
    else if (test.substr(0, 5) == "lab5.") zipf(test);
    else metrics(test);
}
}  // namespace tests
