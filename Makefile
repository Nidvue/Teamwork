# Teamwork - development and release tasks.
#
# Run `make help` for the target list. All Python work uses $(PYTHON) so the
# same Makefile works on Linux, macOS and Windows (GNU make + python3/py).

PYTHON ?= python3
PIP    ?= $(PYTHON) -m pip
DIST   ?= dist
HERE   := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))

.DEFAULT_GOAL := help

.PHONY: help install dev lint format typecheck test test-unit test-integration \
        test-acceptance test-fast test-scope selftest build verify package privacy \
        docs links prose identity clean release-consistency release-consistency-online \
        init release-check ci ci-fast python-floor ci-history

help: ## Show this help.
	@printf 'Teamwork - available targets:\n\n'
	-@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(subst \,/,$(MAKEFILE_LIST)) \
		| sort \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'
	@n=$$(grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(subst \,/,$(MAKEFILE_LIST)) | wc -l); \
		if [ "$$n" -eq 0 ]; then \
			echo 'make help: no documented targets found in: $(MAKEFILE_LIST)' >&2; \
			exit 1; \
		fi
	-@printf '\nPYTHON=%s  PIP=%s  DIST=%s\n' '$(PYTHON)' '$(PIP)' '$(DIST)'

install: ## Install the package (runtime, zero dependencies).
	$(PIP) install .

dev: ## Editable install with the dev extras and the git hooks.
	$(PIP) install -e ".[dev]"
	$(PYTHON) $(HERE)scripts/teamwork.py hooks install

init: dev ## First-run setup: do `make dev`, hooks included.

lint: identity ## Static checks: ruff check, ruff format --check, the no-comment rule and the role-mailbox audit.
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
	$(PYTHON) $(HERE)scripts/check_comments.py

format: ## Auto-format the tree and apply safe lint fixes.
	$(PYTHON) -m ruff format .
	$(PYTHON) -m ruff check --fix .

typecheck: ## Type-check the runtime and scripts with mypy; the author gate runs it, not just the reviewer.
	$(PYTHON) -m mypy src/teamwork scripts

test: ## Run the full test suite.
	$(PYTHON) -m pytest -q

test-unit: ## Run the unit tests.
	$(PYTHON) -m pytest tests/unit -q

test-integration: ## Run the integration tests.
	$(PYTHON) -m pytest tests/integration -q

test-acceptance: ## Run the acceptance tests.
	$(PYTHON) -m pytest tests/acceptance -q

selftest: ## Offline smoke test of the CLI straight from the checkout.
	$(PYTHON) scripts/teamwork.py selftest

build: ## Build the sdist and wheel into dist/.
	$(PYTHON) -m build

verify: ## Build, assert the wheel payload and smoke-test it in a throwaway venv.
	$(PYTHON) scripts/verify_release.py

package: ## Assemble the pi package (@nidvue/teamwork) under dist/.
	$(PYTHON) scripts/build_pi_package.py

privacy: ## Scan the tree, the full git history and the team memory stores for private data.
	$(PYTHON) scripts/privacy_scan.py --tree --history --stores --allow .github/privacy-allow.txt

links: ## Check markdown links, URLs and back-links.
	$(PYTHON) scripts/teamwork.py links

prose: ## Fail a changed prose line on an AI tell; a rewrite keeps every number, id, URL and quote.
	@base=$$(git rev-parse --verify -q origin/main >/dev/null 2>&1 && echo origin/main || echo main); \
		$(PYTHON) $(HERE)scripts/check_prose.py --diff "$$base"

identity: ## Fail when a commit is not authored/committed by the acting role.
	$(PYTHON) $(HERE)scripts/teamwork.py identity --audit --strict-authors

release-consistency: ## Fail when a published fact disagrees with the tree (offline).
	$(PYTHON) scripts/check_release_consistency.py

release-consistency-online: ## Same gate, plus the npm/GitHub/PyPI rules (needs network).
	$(PYTHON) scripts/check_release_consistency.py --online

ci-history: ## Audit GitHub Actions history into dist/ci-history.json and .md.
	@mkdir -p $(DIST)
	$(PYTHON) scripts/ci_history.py --input $${CI_HISTORY_INPUT:-gh} \
		$${CI_HISTORY_DIR:+--dir $$CI_HISTORY_DIR} \
		--json $(DIST)/ci-history.json --md $(DIST)/ci-history.md

docs: links ## Build the documentation site in strict mode (link health first, as CI does).
	$(PYTHON) -m mkdocs build --strict

clean: ## Remove build artefacts and local tool caches (keeps .venv).
	rm -rf $(DIST) build site
	rm -rf src/*.egg-info *.egg-info
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage coverage.xml
	find . \( -path ./.venv -o -path ./.git -o -path ./.tw -o -path ./.pi \) -prune -o \
		-type d -name __pycache__ -exec rm -rf {} +
	@printf 'clean: removed build output and caches\n'

release-check: lint typecheck test selftest verify release-consistency privacy docs links identity ## Run every local gate CI runs, plus the offline selftest.
	@printf 'release-check: all gates passed\n'

python-floor: ## Fail when $(PYTHON) is below the supported 3.11 floor.
	@$(PYTHON) -c "import sys; got = '%d.%d' % sys.version_info[:2]; sys.exit('python-floor: ' + sys.executable + ' is Python ' + got + ', but this project requires 3.11 or newer (pyproject requires-python); pass PYTHON=<interpreter> or run make dev') if sys.version_info < (3, 11) else None"

ci-fast: python-floor lint typecheck prose test-scope ## The single local gate: lint, types, prose, link health, the docs contract, the team records and the touched suite.
	$(PYTHON) $(HERE)scripts/teamwork.py links
	$(PYTHON) -m pytest -q tests/unit/test_docs_contracts.py
	@base=$$(git rev-parse --git-common-dir 2>/dev/null | xargs -r dirname); \
	if [ -n "$$base" ] && { [ -d "$$base/.tw/Teams" ] || [ -d "$$base/.pi/Teamwork/Teams" ]; }; then \
		$(PYTHON) $(HERE)scripts/teamwork.py ledger verify && \
		$(PYTHON) $(HERE)scripts/teamwork.py audit --no-gates; \
	else \
		echo "ci-fast: no team tree for this checkout - the record gates are skipped"; \
	fi

test-fast: ## Run the unit suite without the slow, history-walking tests.
	$(PYTHON) -m pytest -q -n auto --dist worksteal tests/unit -m "not slow"

test-scope: ## Run the tests mapped to the change set; prose costs seconds.
	@scope=$$($(PYTHON) $(HERE)scripts/ci_scope.py --local) || exit 1; \
	echo "$$scope" | grep -E '^scope:' | tail -1; \
	targets=$$($(PYTHON) $(HERE)scripts/ci_scope.py --local --tests) || exit 1; \
	case "$$scope" in \
		*code=true*) if [ -z "$$targets" ]; then \
				echo "test-scope: no mapped target; failing closed to the full suite"; \
				targets=tests; \
			fi; \
			echo "test-scope: shipping change set - running $$targets"; \
			$(PYTHON) -m pytest -q -n auto --dist worksteal $$targets -m "not slow" ;; \
		*) echo "test-scope: prose-only change set - the suite is skipped" ;; \
	esac

ci: release-check ## Alias for the documented one-shot local pipeline.
	@printf 'ci: all gates passed\n'
