.DEFAULT_GOAL := all

PYTHON ?= $(firstword $(wildcard $(CURDIR)/lab7-8/build/venv/bin/python) python3)

CMAKE ?= $(firstword $(wildcard $(CURDIR)/lab7-8/build/venv/bin/cmake) cmake)
CTEST ?= $(firstword $(wildcard $(CURDIR)/lab7-8/build/venv/bin/ctest) ctest)
TEST_ENV := lab7-8/build/tests-venv
TEST_PYTHON ?= $(firstword $(wildcard $(CURDIR)/$(TEST_ENV)/bin/python) $(PYTHON))
TEST_BUILD := lab7-8/build/course-tests
TEST_PATTERN ?= .
TEST_LABEL ?= .

.PHONY: all test indexes database reports setup setup-tests
setup: setup-tests
	$(MAKE) -C lab7-8 setup

setup-tests:
	python3 -m venv "$(TEST_ENV)"
	"$(TEST_ENV)/bin/python" -m pip install -r tests/requirements.txt

all:
	$(MAKE) -C lab7-8

test: all
	$(CMAKE) -S . -B "$(TEST_BUILD)" -DPython3_EXECUTABLE="$(TEST_PYTHON)"
	$(CMAKE) --build "$(TEST_BUILD)"
	$(CTEST) --test-dir "$(TEST_BUILD)" --output-on-failure -R '$(TEST_PATTERN)' -L '$(TEST_LABEL)'

database:
	$(MAKE) -C lab7-8 db-up
	$(MAKE) -C lab7-8 db-import PYTHON="$(PYTHON)"

indexes:
	$(MAKE) -C lab7-8 db-indexes PYTHON="$(PYTHON)"

reports:
	$(MAKE) -C lab3-5/report
	$(MAKE) -C lab6/report
	$(MAKE) -C lab7-8/report
