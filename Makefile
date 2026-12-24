# Everything runs from .venv, so run `make venv` first (requires uv).
# To use a specific Python version: `make venv PYTHON=python3.13`.

VENV ?= $(CURDIR)/.venv
PYTHON = python3
ARGS =
GROUP = dev

# put the venv first in PATH
export PATH := $(VENV)/bin:$(PATH)

# Require .venv, else we'd silently use the system python3. (.DEFAULT is
# what bash completion runs.)
ifeq ($(shell test -d "$(VENV)" && echo 1),)
ifneq ($(filter-out .DEFAULT venv clean help install uninstall,$(MAKECMDGOALS)),)
$(error $(VENV) is missing, run `make venv` first)
endif
endif

.DEFAULT_GOAL := help
.PHONY: clean venv install uninstall

# =====================================================================
# Install
# =====================================================================

clean:  ## Remove build and temp files.
	@rm -rfv -- \
		*.egg-info \
		.coverage \
		.pytest_cache \
		.ruff_cache/ \
		build/ \
		docs/_build/ \
		dist/ \
		htmlcov/
	@find . -path './.*' -prune -o \( \
		-type d -name __pycache__ \
		-o -type f \( \
			-name '*.bak' \
			-o -name '*.orig' \
			-o -name '*.rej' \
			-o -name '*~' \
		\) \
	\) -prune -exec rm -rfv -- {} +

venv:  ## Create .venv if missing, install all deps (or GROUP=docs|lint|test).
	test -d "$(VENV)" || uv venv --python $(PYTHON) --no-managed-python "$(VENV)"
	uv pip install --python "$(VENV)" --upgrade --group $(GROUP) --editable .

install:  ## Install the venvcage command for the user, as a uv tool.
	uv tool install --no-managed-python --editable .
	$(PYTHON) -m venvcage completion bash --install

uninstall:  ## Remove the venvcage command.
	uv tool uninstall venvcage
	rm -fv "$${XDG_DATA_HOME:-$$HOME/.local/share}/bash-completion/completions/venvcage"

# =====================================================================
# Tests
# =====================================================================

test:  ## Run tests.
	$(PYTHON) -m pytest $(ARGS)

test-parallel:  ## Run tests in parallel.
	$(PYTHON) -m pytest -n auto $(ARGS)

test-last-failed:  ## Re-run tests which failed on last run
	$(PYTHON) -m pytest --last-failed $(ARGS)

bench:  ## Measure what the cage costs.
	$(PYTHON) scripts/bench.py $(ARGS)

# =====================================================================
# Linters
# =====================================================================

_ls = $(if $(FILES), printf '%s\n' $(FILES), git ls-files $(1)) | sed 's/.*/"&"/'

ruff:  ## Run ruff linter.
	@$(call _ls,'*.py') | xargs $(PYTHON) -m ruff check --output-format=concise

black:  ## Run black formatter (check only).
	@$(call _ls,'*.py') | xargs $(PYTHON) -m black --check --safe

lint-rst:  ## Run linter for .rst files.
	@$(call _ls,'*.rst') | xargs -r rstwrap --check

lint-toml:  ## Run linter for pyproject.toml.
	@$(call _ls,'*.toml') | xargs toml-sort --check

lint-all:  ## Run all linters.
	$(MAKE) black
	$(MAKE) ruff
	$(MAKE) lint-rst
	$(MAKE) lint-toml

# =====================================================================
# Fixers
# =====================================================================

fix-ruff:  ## Auto-fix ruff warnings.
	@$(call _ls,'*.py') | xargs $(PYTHON) -m ruff check --fix --output-format=concise $(ARGS)

fix-black:  ## Auto-format with black.
	@$(call _ls,'*.py') | xargs $(PYTHON) -m black

fix-rst:  ## Re-wrap .rst files.
	@$(call _ls,'*.rst') | xargs -r rstwrap

fix-toml:  ## Fix pyproject.toml
	@git ls-files '*.toml' | xargs toml-sort

fix-all:  ## Run all fixers.
	$(MAKE) fix-ruff
	$(MAKE) fix-black
	$(MAKE) fix-rst
	$(MAKE) fix-toml

# --- misc

help:  ## Display callable targets.
	@awk -F':.*?## ' '/^[a-zA-Z0-9_.-]+:.*?## / {printf "\033[36m%-24s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST) | sort
