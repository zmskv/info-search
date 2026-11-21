#include "index.h"

#include <stdlib.h>
#include <string.h>

typedef struct {
    uint32_t *docs;
    size_t count;
} Matches;

static Matches merge(Matches left, Matches right, int intersect) {
    size_t capacity = left.count + right.count;
    if (intersect) capacity = left.count < right.count ? left.count : right.count;
    Matches result = {allocate(capacity, sizeof *result.docs), 0};
    size_t i = 0, j = 0;
    while (i < left.count && j < right.count) {
        uint32_t a = left.docs[i], b = right.docs[j];
        if (a == b) {
            result.docs[result.count++] = a;
            ++i;
            ++j;
        } else if (a < b) {
            if (!intersect) result.docs[result.count++] = a;
            ++i;
        } else {
            if (!intersect) result.docs[result.count++] = b;
            ++j;
        }
    }
    if (!intersect) {
        while (i < left.count) result.docs[result.count++] = left.docs[i++];
        while (j < right.count) result.docs[result.count++] = right.docs[j++];
    }
    free(left.docs);
    free(right.docs);
    return result;
}

static Matches complement(Matches input, uint32_t documents) {
    Matches result = {allocate(documents - input.count, sizeof *result.docs), 0};
    size_t i = 0;
    for (uint32_t doc = 0; doc < documents; ++doc) {
        if (i < input.count && input.docs[i] == doc) ++i;
        else result.docs[result.count++] = doc;
    }
    free(input.docs);
    return result;
}

static unsigned hex(char c) {
    if (c >= '0' && c <= '9') return (unsigned)(c - '0');
    if (c >= 'a' && c <= 'f') return (unsigned)(c - 'a' + 10);
    return 16;
}

typedef struct {
    const Term *entry;
    uint32_t offset, cursor;
} PhraseTerm;

static Matches phrase(const Index *index, char *encoded, const char **error) {
    PhraseTerm words[128];
    uint32_t count = 0, anchor = 0;
    char *state = NULL;
    for (char *word = strtok_r(encoded, ":", &state); word; word = strtok_r(NULL, ":", &state)) {
        if (count == sizeof words / sizeof *words) {
            *error = "too many terms in phrase";
            return (Matches){0};
        }
        size_t length = strlen(word);
        if (!length || length % 2) {
            *error = "invalid term";
            return (Matches){0};
        }
        for (size_t i = 0; i < length / 2; ++i) {
            unsigned high = hex(word[i * 2]), low = hex(word[i * 2 + 1]);
            if (high > 15 || low > 15) {
                *error = "invalid term";
                return (Matches){0};
            }
            word[i] = (char)((high << 4) | low);
        }
        const Term *entry = lookup(index, word, (uint32_t)(length / 2));
        if (!entry) return (Matches){0};
        words[count] = (PhraseTerm){entry, count, 0};
        if (entry->count < words[anchor].entry->count) anchor = count;
        ++count;
    }
    if (!count) {
        *error = "empty phrase";
        return (Matches){0};
    }

    const Term *base = words[anchor].entry;
    size_t capacity = base->count < index->documents ? base->count : index->documents;
    Matches result = {allocate(capacity, sizeof *result.docs), 0};
    for (uint32_t i = 0; i < base->count; ++i) {
        uint32_t doc = (uint32_t)(base->positions[i] >> 32);
        uint32_t position = (uint32_t)base->positions[i];
        if ((result.count && result.docs[result.count - 1] == doc) || position < anchor) continue;
        uint64_t start = (uint64_t)position - anchor;
        if (start + count - 1 > UINT32_MAX) continue;
        uint32_t j = 0;
        for (; j < count; ++j) {
            if (j == anchor) continue;
            PhraseTerm *word = &words[j];
            uint64_t target = ((uint64_t)doc << 32) | (start + word->offset);
            const Term *entry = word->entry;
            while (word->cursor < entry->count && entry->positions[word->cursor] < target) {
                ++word->cursor;
            }
            if (word->cursor == entry->count || entry->positions[word->cursor] != target) break;
        }
        if (j == count) result.docs[result.count++] = doc;
    }
    return result;
}

typedef struct {
    const Index *index;
    char *token, *state;
    const char *error;
} Parser;

static void advance(Parser *parser) {
    parser->token = strtok_r(NULL, " \t\r\n", &parser->state);
}

static int at(Parser *parser, char op) {
    return parser->token && parser->token[0] == op && !parser->token[1];
}

static Matches disjunction(Parser *parser, unsigned depth);

static Matches unary(Parser *parser, unsigned depth) {
    if (depth > 128) {
        parser->error = "query nesting too deep";
        return (Matches){0};
    }
    if (at(parser, '!')) {
        advance(parser);
        Matches input = unary(parser, depth + 1);
        if (parser->error) return input;
        return complement(input, parser->index->documents);
    }
    if (at(parser, '(')) {
        advance(parser);
        Matches result = disjunction(parser, depth + 1);
        if (!parser->error) {
            if (at(parser, ')')) advance(parser);
            else parser->error = "missing closing parenthesis";
        }
        return result;
    }
    if (parser->token && parser->token[0] == 't') {
        Matches result = phrase(parser->index, parser->token + 1, &parser->error);
        advance(parser);
        return result;
    }
    parser->error = "expected a term or opening parenthesis";
    return (Matches){0};
}

static Matches conjunction(Parser *parser, unsigned depth) {
    Matches left = unary(parser, depth);
    while (!parser->error && parser->token && !at(parser, '|') && !at(parser, ')')) {
        if (at(parser, '&')) advance(parser);
        Matches right = unary(parser, depth);
        left = merge(left, right, 1);
    }
    return left;
}

static Matches disjunction(Parser *parser, unsigned depth) {
    Matches left = conjunction(parser, depth);
    while (!parser->error && at(parser, '|')) {
        advance(parser);
        Matches right = conjunction(parser, depth);
        left = merge(left, right, 0);
    }
    return left;
}

QueryResult evaluate_query(const Index *index, char *query) {
    Parser parser = {.index = index};
    parser.token = strtok_r(query, " \t\r\n", &parser.state);
    Matches result = disjunction(&parser, 0);
    if (parser.token && !parser.error) parser.error = "unexpected token";
    return (QueryResult){result.docs, result.count, parser.error};
}
