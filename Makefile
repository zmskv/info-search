PYTHON ?= $(firstword $(wildcard $(CURDIR)/lab7-8/build/venv/bin/python) python3)

.PHONY: all test integration indexes database reports setup
setup:
	$(MAKE) -C lab7-8 setup

all:
	$(MAKE) -C lab7-8

test:
	$(MAKE) -C lab7-8 unit
	$(MAKE) integration PYTHON="$(PYTHON)"

integration:
	$(PYTHON) lab4/test_stemmer.py -v
	$(PYTHON) lab5/test_main.py -v
	$(PYTHON) lab6/test_evaluate.py -v
	$(MAKE) -C lab7-8 test PYTHON="$(PYTHON)"

database:
	$(MAKE) -C lab7-8 db-up
	$(MAKE) -C lab7-8 db-import PYTHON="$(PYTHON)"

indexes:
	$(MAKE) -C lab7-8 db-indexes PYTHON="$(PYTHON)"

reports:
	$(MAKE) -C lab3-5/report
	$(MAKE) -C lab6/report
	$(MAKE) -C lab7-8/report
