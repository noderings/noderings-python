# Local gate. `make check` runs what CI enforces: Ruff, mypy --strict, the generated-code
# drift check and the unit tests. Tools come from uv.lock (`uv sync --locked` runs on first use).
RUN ?= uv run --locked
GEN_TMP := build/generated-check

.PHONY: check lint fmt test generate generated hooks

check: lint generated test ## everything CI checks; changes no tracked files

lint: ## Ruff rules, Ruff formatting and mypy --strict (settings in pyproject.toml)
	$(RUN) ruff check .
	$(RUN) ruff format --check .
	$(RUN) mypy

fmt: ## apply Ruff's safe fixes and reformat
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

test: ## unit tests; no token needed (live tests are deselected)
	$(RUN) pytest -q

generate: ## rewrite models.py, _services.py and tests/_operations.py from api/openapi.json
	$(RUN) python tools/generate.py

generated: ## fail when the committed generated code is stale; writes only under build/
	@rm -rf $(GEN_TMP) && mkdir -p $(GEN_TMP)
	$(RUN) python tools/generate.py --out $(GEN_TMP) --tests $(GEN_TMP)
	@diff -q $(GEN_TMP)/models.py src/noderings/models.py \
	  && diff -q $(GEN_TMP)/_services.py src/noderings/_services.py \
	  && diff -q $(GEN_TMP)/_operations.py tests/_operations.py \
	  || { echo "Generated code is stale: run 'make generate' and commit the result."; exit 1; }

hooks: ## run the lint before every git push
	git config core.hooksPath .githooks
