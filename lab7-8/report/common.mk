LATEX ?= xelatex
OUTPUT := ../$(notdir $(abspath ..))_report.pdf

.PHONY: all
all: $(OUTPUT)

$(OUTPUT): report.tex ../../lab7-8/report/common.tex $(EXTRAS)
	mkdir -p .build
	$(LATEX) -interaction=nonstopmode -halt-on-error -output-directory=.build report.tex
	$(LATEX) -interaction=nonstopmode -halt-on-error -output-directory=.build report.tex
	cp .build/report.pdf $(OUTPUT)
