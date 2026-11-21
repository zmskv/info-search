#ifndef INDEX_H
#define INDEX_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    char *term;
    uint32_t bytes, count, capacity;
    uint64_t *positions;
} Term;

typedef struct {
    Term *slots;
    size_t capacity, used;
    uint32_t documents;
} Index;

typedef struct {
    uint64_t positions, pairs, term_chars, term_bytes;
    uint32_t documents, terms;
} BuildStats;

typedef struct {
    uint32_t *docs;
    size_t count;
    const char *error;
} QueryResult;

void *allocate(size_t count, size_t size);
void fail(const char *message);
const Term *lookup(const Index *index, const char *term, uint32_t bytes);
BuildStats build(FILE *input, FILE *output);
Index load(FILE *input);
void release(Index *index);
QueryResult evaluate_query(const Index *index, char *query);

#endif
