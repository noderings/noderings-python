# noderings-python

The official Python SDK for the NodeRings API (`noderings` on PyPI), generated from an OpenAPI spec.

## Commands

- Full check (Ruff, mypy --strict, generated-code drift, unit tests): `make check`
- Lint and types only: `make lint` (`ruff check .`, `ruff format --check .`, `mypy`)
- Lint one file: `uv run ruff check src/noderings/_client.py`
- Fix and format: `make fmt`
- Unit tests: `make test`; one test: `uv run pytest tests/test_client.py -k retry`
- `make hooks` turns on the pre-push hook that runs `make lint`.

CI (`.github/workflows/ci.yml`) runs the same commands. Tool versions come from `uv.lock`
(Ruff is pinned to 0.17.6 in `pyproject.toml`). Live tests (`pytest -m live`) call the real
API and need `NODERINGS_TOKEN`; they are deselected by default.

## Generated code

`src/noderings/models.py`, `src/noderings/_services.py` and `tests/_operations.py` are written
by `tools/generate.py` from `api/openapi.json`. Never edit them by hand: change the generator
or the spec, then run `make generate` and commit the result. `make generated` (part of
`make check`, and a CI job) fails when they are stale.

## Conventions

- Ruff: line length 120, rules E, F, W, I, B, UP, SIM, RUF. mypy runs in strict mode on
  `src/noderings`; every function in hand-written code is fully annotated.
- Python 3.10 is the oldest supported version: no syntax or stdlib newer than that.
- Runtime dependencies are httpx, pydantic and typing-extensions only.
- Conventional Commits. See RELEASING.md for releases.

## Rules

- Never silence a check (nolint, eslint-disable, noqa, type: ignore, `as any`, rubocop:disable)
  to get green. Fix the cause. A suppression needs the specific rule name and a reason.
- Unused `# noqa` comments fail the lint (RUF100); unused `# type: ignore` comments fail mypy.
