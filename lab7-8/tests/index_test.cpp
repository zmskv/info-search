// ЛР 7. Булев индекс и ЛР 8. Булев поиск
extern "C" {
#include "index.h"
}

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace {
void require(bool condition, std::string_view message) {
    if (!condition) throw std::runtime_error(std::string(message));
}

using File = std::unique_ptr<FILE, decltype(&fclose)>;

File temporary_file() {
    File file(tmpfile(), fclose);
    require(file != nullptr, "cannot create a temporary file");
    return file;
}

void number(FILE *file, uint32_t value) {
    require(fwrite(&value, sizeof value, 1, file) == 1, "cannot write number");
}

void string(FILE *file, std::string_view value) {
    number(file, static_cast<uint32_t>(value.size()));
    require(fwrite(value.data(), 1, value.size(), file) == value.size(), "cannot write string");
}

std::string read_string(FILE *file) {
    uint32_t size = 0;
    require(fread(&size, sizeof size, 1, file) == 1 && size <= 128, "invalid string size");
    std::string value(size, '\0');
    require(fread(value.data(), 1, size, file) == size, "truncated string");
    return value;
}

struct Fixture {
    File binary = temporary_file();
    BuildStats stats{};
    Index index{};

    Fixture() {
        File corpus = temporary_file();
        number(corpus.get(), 0);
        number(corpus.get(), 5);
        const std::vector<std::vector<std::string_view>> documents{
            {"город", "нева", "город"}, {"город", "мост", "нева"},
            {"нева", "нева"}, {"город"}, {},
        };
        for (size_t i = 0; i < documents.size(); ++i) {
            string(corpus.get(), i ? "Тест" : "Город и река");
            string(corpus.get(), i ? "" : "https://example.org/1");
            number(corpus.get(), static_cast<uint32_t>(documents[i].size()));
            for (auto token : documents[i]) string(corpus.get(), token);
        }
        rewind(corpus.get());
        stats = build(corpus.get(), binary.get());
        rewind(binary.get());
        index = load(binary.get());
    }

    ~Fixture() {
        release(&index);
    }
};

std::string hex(std::string_view word) {
    static constexpr char digits[] = "0123456789abcdef";
    std::string output;
    for (unsigned char c : word) {
        output += digits[c >> 4];
        output += digits[c & 15];
    }
    return output;
}

void check(const Index &index, std::string query, std::initializer_list<uint32_t> expected) {
    QueryResult result = evaluate_query(&index, query.data());
    std::unique_ptr<uint32_t, decltype(&free)> buffer(result.docs, free);
    require(!result.error, result.error ? result.error : "");
    require(result.count == expected.size(), "different result count");
    size_t i = 0;
    for (uint32_t doc : expected) require(result.docs[i++] == doc, "different document or order");
}

void run(const std::string &test, Fixture &fixture) {
    const std::string city = "t" + hex("город");
    const std::string river = "t" + hex("нева");
    const std::string bridge = "t" + hex("мост");
    const std::string unknown = "t" + hex("отсутствует");
    const Index &index = fixture.index;

    if (test == "format") {
        rewind(fixture.binary.get());
        std::array<unsigned char, 16> header{};
        const std::array<unsigned char, 16> expected{
            'M', 'A', 'I', 'I', 'R', '0', '1', 0, 0, 0, 0, 0, 5, 0, 0, 0,
        };
        require(fread(header.data(), 1, header.size(), fixture.binary.get()) == header.size(),
                "truncated binary header");
        require(header == expected, "wrong version, mode or document count");
        require(fixture.stats.documents == 5 && fixture.stats.terms == 3, "wrong index size");
    } else if (test == "catalog") {
        require(fseek(fixture.binary.get(), 16, SEEK_SET) == 0, "missing metadata");
        require(read_string(fixture.binary.get()) == "Город и река", "wrong UTF-8 title");
        require(read_string(fixture.binary.get()) == "https://example.org/1", "wrong URL");
        require(index.documents == 5, "lost an empty document");
    } else if (test == "postings") {
        const std::string term = "город";
        const Term *entry = lookup(&index, term.data(), static_cast<uint32_t>(term.size()));
        require(entry && entry->count == 4, "incorrect postings count");
        const std::vector<uint64_t> positions(entry->positions, entry->positions + entry->count);
        require(positions == std::vector<uint64_t>{0, 2, UINT64_C(1) << 32, UINT64_C(3) << 32},
                "wrong packed positions");
        require(fixture.stats.positions == 9 && fixture.stats.pairs == 7, "wrong corpus counts");
        require(fixture.stats.term_chars == 13 && fixture.stats.term_bytes == 26, "wrong UTF-8 lengths");
    } else if (test == "intersection") {
        check(index, city + " " + river, {0, 1});
        check(index, city + " & " + river + " & " + bridge, {1});
        check(index, city + " & " + unknown, {});
    } else if (test == "union") {
        check(index, city + " | " + river, {0, 1, 2, 3});
        check(index, bridge + " | " + city + " & " + river, {0, 1});
        check(index, "( " + bridge + " | " + city + " ) & ! " + river, {3});
    } else if (test == "complement") {
        check(index, "! " + unknown, {0, 1, 2, 3, 4});
        check(index, "! " + city, {2, 4});
        check(index, "! ! " + bridge, {1});
    } else if (test == "phrase") {
        check(index, city + ":" + hex("нева"), {0});
        check(index, river + ":" + hex("нева"), {2});
        check(index, city + ":" + hex("нева") + ":" + hex("нева"), {});
        check(index, city + ":" + hex("город"), {});
    } else if (test == "invalid") {
        for (std::string query : {"(", "xyz", "t00 | | t00", "t00 &", "( t00", "t00 )", "tgg"}) {
            QueryResult result = evaluate_query(&index, query.data());
            std::unique_ptr<uint32_t, decltype(&free)> buffer(result.docs, free);
            require(result.error != nullptr, "invalid query was accepted");
        }
        check(index, city, {0, 1, 3});
    } else {
        throw std::runtime_error("unknown test");
    }
}
}  // namespace

int main(int argc, char *argv[]) {
    if (argc != 2) return EXIT_FAILURE;
    try {
        Fixture fixture;
        run(argv[1], fixture);
    } catch (const std::exception &error) {
        std::fprintf(stderr, "%s: %s\n", argv[1], error.what());
        return EXIT_FAILURE;
    }
    return EXIT_SUCCESS;
}
