.DEFAULT_GOAL := help
ARGS ?=

.PHONY: help setup lint format test check \
        digital-downloads.build-zips digital-downloads.build-bundles \
        digital-downloads.upload-gcs digital-downloads.send-delivery-links \
        print.pod-prep print.cover-place \
        invoicing.build-csv invoicing.build-dashboard invoicing.generate \
        invoicing.download invoicing.list-unpaid invoicing.inspect \
        invoicing.rename invoicing.send invoicing.send-one invoicing.send-reminders

help: ## Show this help
	@grep -E '^[a-zA-Z0-9_.-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  %-34s %s\n", $$1, $$2}'

setup: ## Install every package into the one shared .venv
	uv sync --all-packages

lint: ## Ruff-check the whole workspace in one pass
	uv run ruff check .

format: ## Ruff-format the whole workspace
	uv run ruff format .

test: ## Run every package's tests, on invented data and without network
	uv run --all-packages pytest

check: lint test ## Lint, then tests

# --- digital-downloads --------------------------------------------------------
digital-downloads.build-zips: ## Build per-backer digital deliverable zips
	uv run --package digital-downloads build-zips $(ARGS)

digital-downloads.build-bundles: ## Build per-bundle zips + bundle_assignments.csv
	uv run --package digital-downloads build-bundles $(ARGS)

digital-downloads.upload-gcs: ## Upload bundle zips to GCS + generate signed URLs
	uv run --package digital-downloads upload-gcs $(ARGS)

digital-downloads.send-delivery-links: ## Email signed delivery links via Mailgun
	uv run --package digital-downloads send-delivery-links $(ARGS)

# --- print ---------------------------------------------------------------------
print.pod-prep: ## Prep interior PDF for print-on-demand
	uv run --package print-tools pod-prep $(ARGS)

print.cover-place: ## Place cover art onto the POD cover template
	uv run --package print-tools cover-place $(ARGS)

# --- invoicing -------------------------------------------------------------------
invoicing.build-csv: ## Build the invoicing CSV from backer/shipping data
	uv run --package invoicing invoice-build-csv $(ARGS)

invoicing.build-dashboard: ## Build the customer dashboard spreadsheet
	uv run --package invoicing invoice-build-dashboard $(ARGS)

invoicing.generate: ## Generate PayPal invoices
	uv run --package invoicing invoice-generate $(ARGS)

invoicing.download: ## Download invoice records from PayPal
	uv run --package invoicing invoice-download $(ARGS)

invoicing.list-unpaid: ## List unpaid invoices
	uv run --package invoicing invoice-list-unpaid $(ARGS)

invoicing.inspect: ## Inspect an invoicer record
	uv run --package invoicing invoice-inspect $(ARGS)

invoicing.rename: ## Rename an invoicer
	uv run --package invoicing invoice-rename $(ARGS)

invoicing.send: ## Send invoice emails
	uv run --package invoicing invoice-send $(ARGS)

invoicing.send-one: ## Send a single invoice email
	uv run --package invoicing invoice-send-one $(ARGS)

invoicing.send-reminders: ## Send unpaid-invoice reminder emails
	uv run --package invoicing invoice-send-reminders $(ARGS)
