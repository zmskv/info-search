CC ?= cc
CFLAGS ?= -std=c11 -O3 -Wall -Wextra -Wpedantic
PYTHON ?= $(firstword $(wildcard $(CURDIR)/build/venv/bin/python) python3)
# Let the CLI select both sources unless the caller supplies CORPUS.
INDEX_CORPUS_ARGS := $(if $(CORPUS),--corpus "$(CORPUS)")
CORPUS ?= ../lab1/corpus/wikipedia
INDEX ?= build/stem.idx

.PHONY: all index exact synthetic stress test report
all: build/engine

build/engine: engine.c index.c index.h search.c
	mkdir -p build
	$(CC) $(CFLAGS) -D_POSIX_C_SOURCE=200809L -o $@ engine.c index.c search.c

index: build/engine
	$(PYTHON) main.py build $(INDEX_CORPUS_ARGS) --index "$(INDEX)"

exact: build/engine
	$(PYTHON) main.py build $(INDEX_CORPUS_ARGS) --index build/exact.idx --mode exact

synthetic:
	$(PYTHON) synthetic.py --corpus "$(CORPUS)" --out build/synthetic

stress: build/engine synthetic
	$(PYTHON) main.py build --corpus "$(CORPUS)" --corpus build/synthetic --index build/stress.idx

test:
	$(MAKE) -C .. test TEST_PATTERN='^(lab7|lab8|core)[.]'

report:
	$(MAKE) -C report

CMAKE ?= $(firstword $(wildcard $(CURDIR)/build/venv/bin/cmake) cmake)
CTEST ?= $(firstword $(wildcard $(CURDIR)/build/venv/bin/ctest) ctest)
MONGO_URI ?= mongodb://127.0.0.1:27118
COMPOSE ?= docker compose -p mai-ir -f mongo/compose.yaml

.PHONY: unit db-up db-import db-indexes setup

setup:
	python3 -m venv build/venv
	build/venv/bin/python -m pip install -r mongo/requirements.txt -r ../lab5/requirements.txt 'cmake>=3.18,<5'

unit:
	$(CMAKE) -S . -B build/ctest
	$(CMAKE) --build build/ctest
	$(CTEST) --test-dir build/ctest --output-on-failure

db-up:
	$(COMPOSE) up -d config shard-a shard-b router
	$(COMPOSE) run --rm init

db-import: synthetic
	$(PYTHON) database.py --uri "$(MONGO_URI)" import --corpus "$(CORPUS)" --corpus build/synthetic

db-indexes: build/engine
	$(PYTHON) main.py build --mongo-uri "$(MONGO_URI)" --index "$(INDEX)"
	$(PYTHON) main.py build --mongo-uri "$(MONGO_URI)" --index build/exact.idx --mode exact
