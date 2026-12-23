# Contributing

Thanks for helping improve noderings-python.

1. Open an issue before large changes.
2. Do not edit `src/noderings/models.py`, `src/noderings/_services.py` or `tests/_operations.py`
   by hand. Change the generator in `tools/generate.py` (or update `api/openapi.json`) and run
   `make generate` (`uv run python tools/generate.py`). CI fails when the generated code is stale.
3. `make check` must pass: it runs `ruff check .`, `ruff format --check .`, `mypy`, the
   generated-code check and `pytest` through `uv run`, as CI does. `make fmt` fixes what Ruff
   can. The unit tests need no token.
4. For changes that affect requests, also run the live tests against your own organization:

   ```sh
   NODERINGS_TOKEN=... uv run pytest -m live -s
   ```

   They create and delete throwaway resources. `NODERINGS_TEST_BILLED=1` (with
   `NODERINGS_TEST_PLAN_ID` and `NODERINGS_TEST_REGION_ID`) also creates a virtual machine,
   which is billed for the minutes it exists.
5. Use [Conventional Commits](https://www.conventionalcommits.org/) and sign off your commits
   (`git commit -s`) for the [Developer Certificate of Origin](https://developercertificate.org/).

Report security problems privately as described in [SECURITY.md](SECURITY.md).
