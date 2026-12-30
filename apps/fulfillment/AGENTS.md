# AGENTS.md

This file provides guidance to coding agents when working with code in this repository.

## What this is

This folder is `apps/fulfillment` of the Sickle & Torch monorepo. "Root" below means this folder; run `make` and `uv` from here.

A uv workspace monorepo for Lore Play Press / Sickle & Torch backer-fulfillment tooling, formed by
merging four previously-independent repos: `digital-downloads` (which absorbed the former
`send-digital-downloads`/`sickle-mailing-tools`), `print`, `invoicing`, and `mailgun-client`. Git
history was not preserved in the merge — the prior standalone repos live on, untouched, as
`apps/_archive-*` in the Lore Play Press folder that holds this repository, kept only as a reference/backup.

Each package still has its own `pyproject.toml`, `src/<package>/`, `data/{inputs,outputs}`,
`.env`/`.env.example`, `.gitignore`, and `README.md`/`CLAUDE.md` — read the package's own
`CLAUDE.md` before working in it, this file only covers the workspace-level layer.

## Workspace mechanics

- **One shared environment**: `[tool.uv.workspace] members = ["packages/*"]` in the root
  `pyproject.toml` — `uv sync --all-packages` (aliased as `make setup`) installs every package's
  dependencies into one `.venv` and produces one `uv.lock` at the workspace root. The root itself
  is `tool.uv.package = false` — it's not a buildable package, just an anchor for shared config.
- **Running a package's console script**: `uv run --package <name> <script>`, where `<name>` is
  that package's own `[project] name` (e.g. `print-tools` for the `print/` directory, not `print`)
  — this works from anywhere in the workspace, no `cd` needed. The root `Makefile` wraps every
  script as a namespaced target (`digital-downloads.build-bundles`, `print.pod-prep`,
  `invoicing.generate`, ...) that does exactly this; run `make help` for the full list, and pass
  extra CLI flags through `ARGS` (e.g. `make print.pod-prep ARGS="--pdfx"`).
- **`mailgun-client`** is a real workspace member now, not a relative-path hack: both
  `digital-downloads` and `invoicing` declare `[tool.uv.sources] mailgun-client = { workspace =
  true }` rather than the old `{ path = "../mailgun-client", editable = true }`.

## Ruff config: centralized via `extend`, not glob-based `src`

The root `pyproject.toml` holds the shared `[tool.ruff]`/`[tool.ruff.lint]` block (identical rules
every package used standalone: `line-length = 120`, `target-version = "py311"`, `select = ["E4",
"E7", "E9", "F", "I", "UP", "B"]`). Each package's own `pyproject.toml` has:

```toml
[tool.ruff]
extend = "../../pyproject.toml"
src = ["src"]
```

**Do not** replace this with a root-level glob like `src = ["packages/*/src"]` instead of per-package
`extend` blocks — that was tried and reverted. A glob `src` at the workspace root makes ruff's
import-sorter treat *every* package's source (including sibling packages like `mailgun_client`) as
first-party from every other package's point of view, which reclassifies `from mailgun_client
import ...` as a first-party import instead of third-party and breaks import-block ordering
(`I001`) in every file that imports it — confirmed by running `ruff check .` against the original
standalone repos (clean) vs. the glob-based workspace config (5 spurious failures). The
`extend`-based setup keeps each package's own `src/` scoped to itself, exactly matching each
package's prior standalone behavior, while still inheriting the shared line-length/select rules.

Run `make lint` (`uv run ruff check .`) from the workspace root to check everything in one pass —
`make check` runs lint and then the tests.

## Tests

`make test` (`uv run --all-packages pytest`) runs `packages/<name>/tests/`. pytest is in the root `dev` group and configured in
the root `pyproject.toml`, with `--import-mode=importlib` because every package has its own `tests/` folder.

- Rows are invented. Never copy a name, address or email from `data/inputs/` into a test.
- The root `conftest.py` blocks sockets for every test. The Mailgun client is tested with a mocked transport.
- The tests cover the pure logic: invoicing CSVs, amounts and email variables, which pledges give which files, print page
  sizes (no poppler or Ghostscript needed) and the Mailgun request. The PayPal, GCS and send commands have no test.
- Never run a console script or a send, upload or invoice `make` target to try a change: they reach real backers and accounts.

## `apps/_archive-*` siblings

`apps/_archive-digital-downloads`, `apps/_archive-send-digital-downloads`, `apps/_archive-print`,
`apps/_archive-invoicing`, `apps/_archive-mailgun-client` are the original standalone repos,
renamed but otherwise untouched, kept as a safety net during the transition to this workspace.
They are not wired into anything and can be deleted once this workspace has been in use for a
while and nothing is found to be missing.
