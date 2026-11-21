#include "index.h"

#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static void search(const Index *index, char *query) {
    struct timespec start, end;
    clock_gettime(CLOCK_MONOTONIC, &start);
    QueryResult result = evaluate_query(index, query);
    clock_gettime(CLOCK_MONOTONIC, &end);
    int64_t ns = (end.tv_sec - start.tv_sec) * INT64_C(1000000000) + end.tv_nsec - start.tv_nsec;
    if (result.error) {
        printf("ERR\t%s\n", result.error);
    } else {
        printf("OK\t%" PRId64 "\t%zu", ns, result.count);
        for (size_t i = 0; i < result.count; ++i) printf("\t%" PRIu32, result.docs[i]);
        putchar('\n');
    }
    free(result.docs);
}

int main(int argc, char **argv) {
    const uint16_t endian = 1;
    if (*(const unsigned char *)&endian != 1) fail("little-endian host required");
    if (argc != 3) fail("usage: engine build|search INDEX");
    if (!strcmp(argv[1], "build")) {
        FILE *output = fopen(argv[2], "wb");
        if (!output) fail("cannot open output index");
        BuildStats stats = build(stdin, output);
        if (fclose(output)) fail("cannot close index");
        printf("{\"documents\":%" PRIu32 ",\"terms\":%" PRIu32 ",\"positions\":%" PRIu64
               ",\"pairs\":%" PRIu64 ",\"term_chars\":%" PRIu64 ",\"term_bytes\":%" PRIu64 "}\n",
               stats.documents, stats.terms, stats.positions, stats.pairs, stats.term_chars, stats.term_bytes);
    } else if (!strcmp(argv[1], "search")) {
        FILE *input = fopen(argv[2], "rb");
        if (!input) fail("cannot open index");
        Index index = load(input);
        fclose(input);
        puts("READY");
        fflush(stdout);
        char *line = NULL;
        size_t capacity = 0;
        while (getline(&line, &capacity, stdin) >= 0) {
            search(&index, line);
            fflush(stdout);
        }
        free(line);
        release(&index);
    } else {
        fail("unknown command");
    }
}
