#include "index.h"

#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

/* The file starts with these 8 bytes, then an LE mode, document count and
   length-prefixed UTF-8 (title, URL) records. The term count follows. */
static const char magic[] = "MAIIR01";

void fail(const char *message) {
    fprintf(stderr, "%s\n", message);
    exit(EXIT_FAILURE);
}

void *allocate(size_t count, size_t size) {
    if (!count) return NULL;
    if (count > SIZE_MAX / size) fail("allocation overflow");
    void *memory = calloc(count, size);
    if (!memory) fail("out of memory");
    return memory;
}

static void read_bytes(FILE *file, void *data, size_t bytes) {
    if (bytes && fread(data, 1, bytes, file) != bytes) fail("truncated input");
}

static void write_bytes(FILE *file, const void *data, size_t bytes) {
    if (bytes && fwrite(data, 1, bytes, file) != bytes) fail("cannot write index");
}

/* Bulk I/O of fixed-width integers is used on little-endian hosts. */
static uint32_t read32(FILE *file) {
    uint32_t value;
    read_bytes(file, &value, sizeof value);
    return value;
}

static void write32(FILE *file, uint32_t value) {
    write_bytes(file, &value, sizeof value);
}

static char *read_string(FILE *file, uint32_t *bytes) {
    *bytes = read32(file);
    if (*bytes > 16 * 1024 * 1024) fail("oversized input string");
    char *value = allocate((size_t)*bytes + 1, 1);
    read_bytes(file, value, *bytes);
    return value;
}

static void copy_string(FILE *from, FILE *to) {
    uint32_t length;
    char *value = read_string(from, &length);
    write32(to, length);
    write_bytes(to, value, length);
    free(value);
}

static size_t slot_for(const Index *index, const char *term, uint32_t bytes) {
    uint64_t hash = UINT64_C(14695981039346656037);
    for (uint32_t i = 0; i < bytes; ++i) {
        hash ^= (unsigned char)term[i];
        hash *= UINT64_C(1099511628211);
    }
    size_t slot = (size_t)hash & (index->capacity - 1);
    while (index->slots[slot].term) {
        Term *entry = &index->slots[slot];
        if (entry->bytes == bytes && !memcmp(entry->term, term, bytes)) break;
        slot = (slot + 1) & (index->capacity - 1);
    }
    return slot;
}

const Term *lookup(const Index *index, const char *term, uint32_t bytes) {
    if (!index->capacity) return NULL;
    const Term *entry = &index->slots[slot_for(index, term, bytes)];
    return entry->term ? entry : NULL;
}

static void grow(Index *index) {
    if (index->capacity > SIZE_MAX / 2) fail("dictionary too large");
    Index bigger = {0};
    bigger.capacity = index->capacity ? index->capacity * 2 : 1024;
    bigger.slots = allocate(bigger.capacity, sizeof *bigger.slots);
    for (size_t i = 0; i < index->capacity; ++i) {
        Term entry = index->slots[i];
        if (entry.term) bigger.slots[slot_for(&bigger, entry.term, entry.bytes)] = entry;
    }
    free(index->slots);
    index->capacity = bigger.capacity;
    index->slots = bigger.slots;
}

static Term *insert(Index *index, char *term, uint32_t bytes) {
    if (!index->capacity || index->used >= index->capacity / 2) grow(index);
    Term *entry = &index->slots[slot_for(index, term, bytes)];
    if (entry->term) {
        free(term);
    } else {
        entry->term = term;
        entry->bytes = bytes;
        ++index->used;
    }
    return entry;
}

static void add_position(Term *term, uint64_t value) {
    if (term->count == term->capacity) {
        uint64_t capacity = term->capacity ? (uint64_t)term->capacity * 2 : 1;
        if (capacity > UINT32_MAX || capacity > SIZE_MAX / sizeof value) {
            fail("postings list too large");
        }
        void *positions = realloc(term->positions, (size_t)capacity * sizeof value);
        if (!positions) fail("out of memory");
        term->positions = positions;
        term->capacity = (uint32_t)capacity;
    }
    term->positions[term->count++] = value;
}

void release(Index *index) {
    for (size_t i = 0; i < index->capacity; ++i) {
        free(index->slots[i].term);
        free(index->slots[i].positions);
    }
    free(index->slots);
}

BuildStats build(FILE *input, FILE *output) {
    Index index = {0};
    uint32_t mode = read32(input);
    if (mode > 1) fail("unknown normalization");
    index.documents = read32(input);
    write_bytes(output, magic, sizeof magic);
    write32(output, mode);
    write32(output, index.documents);

    uint64_t total = 0, term_chars = 0, term_bytes = 0, pairs = 0;
    for (uint32_t doc = 0; doc < index.documents; ++doc) {
        copy_string(input, output);
        copy_string(input, output);
        uint32_t count = read32(input);
        total += count;
        for (uint32_t pos = 0; pos < count; ++pos) {
            uint32_t length;
            char *text = read_string(input, &length);
            if (!length) fail("empty term");
            Term *term = insert(&index, text, length);
            if (!term->count) {
                term_bytes += length;
                for (uint32_t i = 0; i < length; ++i) {
                    term_chars += ((unsigned char)term->term[i] & 0xc0) != 0x80;
                }
            }
            if (!term->count || (term->positions[term->count - 1] >> 32) != doc) ++pairs;
            add_position(term, ((uint64_t)doc << 32) | pos);
        }
    }
    if (getc(input) != EOF || ferror(input)) fail("invalid document stream");
    if (index.used > UINT32_MAX) fail("too many terms");
    write32(output, (uint32_t)index.used);
    for (size_t i = 0; i < index.capacity; ++i) {
        const Term *entry = &index.slots[i];
        if (!entry->term) continue;
        write32(output, entry->bytes);
        write_bytes(output, entry->term, entry->bytes);
        write32(output, entry->count);
        write_bytes(output, entry->positions, (size_t)entry->count * sizeof(uint64_t));
    }
    BuildStats stats = {
        .positions = total, .pairs = pairs, .term_chars = term_chars, .term_bytes = term_bytes,
        .documents = index.documents, .terms = (uint32_t)index.used
    };
    release(&index);
    return stats;
}

static void skip_string(FILE *input, off_t end) {
    uint32_t bytes = read32(input);
    off_t position = ftello(input);
    if (position < 0 || position > end || bytes > (uint64_t)(end - position) ||
        fseeko(input, bytes, SEEK_CUR)) fail("invalid metadata");
}

Index load(FILE *input) {
    Index index = {0};
    if (fseeko(input, 0, SEEK_END)) fail("cannot seek index");
    off_t end = ftello(input);
    if (end < 0 || fseeko(input, 0, SEEK_SET)) fail("cannot seek index");

    char signature[sizeof magic];
    read_bytes(input, signature, sizeof signature);
    if (memcmp(magic, signature, sizeof magic) || read32(input) > 1) fail("unknown index format");
    index.documents = read32(input);
    for (uint32_t doc = 0; doc < index.documents; ++doc) {
        skip_string(input, end);
        skip_string(input, end);
    }

    uint32_t entries = read32(input);
    for (uint32_t i = 0; i < entries; ++i) {
        uint32_t length;
        char *term = read_string(input, &length);
        uint32_t count = read32(input);
        off_t offset = ftello(input);
        if (!length || !count || offset < 0 || offset > end ||
            (uint64_t)count * sizeof(uint64_t) > (uint64_t)(end - offset) ||
            lookup(&index, term, length)) fail("invalid dictionary entry");
        Term *entry = insert(&index, term, length);
        entry->positions = allocate(count, sizeof *entry->positions);
        entry->count = count;
        read_bytes(input, entry->positions, (size_t)count * sizeof *entry->positions);
        for (uint32_t p = 0; p < count; ++p) {
            if ((entry->positions[p] >> 32) >= index.documents ||
                (p && entry->positions[p] <= entry->positions[p - 1])) {
                fail("invalid position list");
            }
        }
    }
    if (getc(input) != EOF || ferror(input)) fail("invalid index ending");
    return index;
}

