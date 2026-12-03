XELATEX ?= xelatex
BUILD := .build
PDF := ../pdf/info-search-full-report.pdf

.PHONY: all
all: $(PDF)

$(PDF): report.tex style.tex results.tex sources.tex $(wildcard sections/*.tex) zipf.pdf Makefile
	mkdir -p $(BUILD) $(dir $@)
	$(XELATEX) -halt-on-error -interaction=nonstopmode -output-directory=$(BUILD) report.tex
	$(XELATEX) -halt-on-error -interaction=nonstopmode -output-directory=$(BUILD) report.tex
	$(XELATEX) -halt-on-error -interaction=nonstopmode -output-directory=$(BUILD) report.tex
	cp $(BUILD)/report.pdf $@
