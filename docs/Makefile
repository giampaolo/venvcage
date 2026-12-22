# Makefile for Sphinx documentation

PYTHON = python3
export PATH := $(CURDIR)/../.venv/bin:$(PATH)
SPHINXBUILD = $(PYTHON) -m sphinx
SPHINXAUTOBUILD = sphinx-autobuild
SPHINXOPTS = --fail-on-warning --jobs=auto
BUILDDIR = _build
DOCTREES = $(BUILDDIR)/doctrees
OUTDIR = $(BUILDDIR)/html
DIRHTML = -b dirhtml -d $(DOCTREES) . $(OUTDIR)
# "make autoreload" gets its own dir. Sharing one with the other targets makes
# them delete files from under each other.
LIVEDIR = $(BUILDDIR)/live
LIVE_DIRHTML = -b dirhtml -d $(LIVEDIR)/doctrees . $(LIVEDIR)/html

# --- build

clean:  ## Remove all build files
	rm -rf $(BUILDDIR)

html:  ## Generate doc in HTML format. Warnings are turned into failures.
	$(SPHINXBUILD) $(SPHINXOPTS) $(DIRHTML)

autoreload:  ## Rebuild HTML + live-reload browser on file changes (requires sphinx-autobuild)
	$(SPHINXAUTOBUILD) $(SPHINXOPTS) $(LIVE_DIRHTML)

autoreload-hard:  ## Same as above but re-writes all files on every refresh
	rm -rf $(LIVEDIR)
	$(SPHINXAUTOBUILD) $(SPHINXOPTS) -a $(LIVE_DIRHTML)

# --- checkers

check-links:  ## Check links. Prints only broken URLs / warnings.
	$(SPHINXBUILD) $(SPHINXOPTS) --quiet -b linkcheck -d $(DOCTREES) . $(BUILDDIR)/linkcheck
	@echo "Link check complete; full report in $(BUILDDIR)/linkcheck/output.txt."

help: ## Display callable targets.
	@awk -F':.*?## ' '/^[a-zA-Z0-9_.-]+:.*?## / {printf "\033[36m%-24s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST) | sort
