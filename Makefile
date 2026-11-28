UV ?= uv
NPM ?= npm
PYTHON ?= 3.12
-include .env

BENCH2PAPER_DATA_DIR ?= .bench2paper
STANDALONE_HTML ?= $(BENCH2PAPER_DATA_DIR)/bench2paper-demo.html
UV_CACHE_DIR ?= $(CURDIR)/.cache/uv
npm_config_cache ?= $(CURDIR)/.cache/npm
PLAYWRIGHT_BROWSERS_PATH ?= $(CURDIR)/.cache/playwright
MPLCONFIGDIR ?= $(CURDIR)/.cache/matplotlib
XDG_CACHE_HOME ?= $(CURDIR)/.cache
export BENCH2PAPER_DATA_DIR UV_CACHE_DIR npm_config_cache PLAYWRIGHT_BROWSERS_PATH MPLCONFIGDIR XDG_CACHE_HOME
export BENCH2PAPER_RUNNER BENCH2PAPER_RUNNER_REVISION DEMO_MODE
export BENCH2PAPER_P2_DESIGN BENCH2PAPER_P2_STATS BENCH2PAPER_ENABLE_SYNTH_LLM

RUN = $(UV) run --locked --no-sync

.PHONY: setup setup-offline fixtures dev demo1 prewarm demo-verify standalone standalone-test test e2e

setup:
	$(UV) sync --locked --python $(PYTHON)
	$(NPM) --prefix web ci
	cd web && $(NPM) exec -- playwright install --no-shell chromium

setup-offline:
	$(UV) sync --offline --locked --python $(PYTHON)
	$(NPM) --prefix web ci --offline
	cd web && node -e 'require("playwright").chromium.launch({ channel: "chromium", args: ["--disable-gpu"] }).then(browser => browser.close()).catch(error => { console.error(error); process.exitCode = 1 })'

fixtures:
	$(RUN) python -m demo.fixtures "$(BENCH2PAPER_DATA_DIR)/fixtures"

dev: fixtures
	$(RUN) python -m demo.dev

demo1:
	$(RUN) python -m demo.checks demo1

prewarm:
	$(RUN) python -m demo.checks prewarm

demo-verify:
	$(RUN) python -m demo.checks verify-demo
	cd web && BENCH2PAPER_BROWSER_DEMO_DATA_DIR="$(abspath $(BENCH2PAPER_DATA_DIR))" $(NPM) exec --offline -- playwright test

standalone:
	$(NPM) --prefix web run build
	$(RUN) python -m demo.standalone "$(STANDALONE_HTML)"

standalone-test:
	cd web && BENCH2PAPER_STANDALONE_HTML="$(abspath $(STANDALONE_HTML))" $(NPM) exec --offline -- playwright test

test:
	$(RUN) pytest -q
	$(NPM) --prefix web run build

e2e: test
	$(RUN) python -m demo.checks e2e
	cd web && $(NPM) exec --offline -- playwright test
