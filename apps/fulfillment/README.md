# fulfillment

Lore Play Press / Sickle & Torch fulfillment tooling — a single [uv](https://docs.astral.sh/uv/)
workspace containing four Python packages that used to be independent repos:

| Package | What it does | Key commands |
|---|---|---|
| [digital-downloads](packages/digital-downloads/) | Build deliverable zips, GCS signed-URL delivery, email delivery links | `build-bundles`, `upload-gcs`, `send-delivery-links` |
| [print](packages/print/) | Prep PDFs for DriveThruRPG print-on-demand | `pod-prep`, `cover-place` |
| [invoicing](packages/invoicing/) | PayPal invoices + Mailgun delivery for backer shipping | `invoice-generate`, `invoice-send`, ... |
| [mailgun-client](packages/mailgun-client/) | Shared Mailgun HTTP client — workspace dependency, not a standalone tool | — |

All four share one `.venv`, one `uv.lock`, and one ruff config (centralized in the root
`pyproject.toml`; each package's own `pyproject.toml` `extend`s it, overriding only `src` so its
own code — not sibling packages — is treated as first-party for import sorting).

## Setup

```bash
make setup      # uv sync --all-packages — installs every package into the one shared .venv
```

## Running commands

Every command in every package is wrapped as a namespaced `make` target — see `make help` for the
full list. Pass extra flags through `ARGS`:

```bash
make help
make digital-downloads.build-bundles ARGS="--dry-run"
make print.pod-prep ARGS="data/inputs/MyBook.pdf --trim 7x10"
make invoicing.generate
```

Or invoke `uv run --package <name> <command>` directly (package names are each package's
`pyproject.toml` `[project] name`, e.g. `print-tools` for `print`, not the directory name).

## Linting

```bash
make lint      # uv run ruff check .   — whole workspace in one pass
make format    # uv run ruff format .
```

## Notes

- Each package keeps its own `data/{inputs,outputs}`, `.env`/`.env.example`, and `.gitignore` —
  secrets and generated artifacts stay scoped to the package that owns them.
- `mailgun-client` is a workspace member (`{ workspace = true }` in `[tool.uv.sources]`), consumed
  by both `digital-downloads` and `invoicing`.
- This workspace's history is part of this repository's, from the merge of the four packages on.
  Their earlier history is in the old standalone repos (see `AGENTS.md`).
