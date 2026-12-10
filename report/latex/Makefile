PDFLATEX ?= pdflatex
BUILD := .build/pdflatex
export TEXMFVAR := $(abspath $(BUILD)/texmf-var)
PDF := ../pdf/info-search-full-report.pdf

.PHONY: all
all: $(PDF)

$(PDF): report.tex style.tex styles/log-style.sty results.tex sources.tex $(wildcard sections/*.tex) zipf.pdf Makefile
	mkdir -p $(BUILD) $(TEXMFVAR) $(dir $@)
	$(PDFLATEX) -halt-on-error -interaction=nonstopmode -output-directory=$(BUILD) report.tex
	$(PDFLATEX) -halt-on-error -interaction=nonstopmode -output-directory=$(BUILD) report.tex
	$(PDFLATEX) -halt-on-error -interaction=nonstopmode -output-directory=$(BUILD) report.tex
	cp $(BUILD)/report.pdf $@
