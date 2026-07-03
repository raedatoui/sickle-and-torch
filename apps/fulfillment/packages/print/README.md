# print-tools

Prepares a single source PDF into **DriveThruRPG** print-on-demand submission files: a cover
PDF placed on the DriveThruRPG cover template, and an interior PDF scaled to trim + bleed.

## Layout

```
src/print_tools/
├── pod_prep.py       # full tool: cover + interior + optional PDF/X-1a
├── cover_place.py    # place a pre-made cover spread onto a template
└── PDFX1a_def.ps     # Ghostscript PDF/X-1a definition (loaded next to the modules)
data/
├── inputs/    # DriveThruRPG cover templates (ColorPF__*.pdf) + your source PDFs
└── outputs/   # generated cover/interior PDFs (gitignored)
```

## Prerequisites

System tools (not pip-installable):

```bash
brew install ghostscript poppler   # gs (PDF/X-1a) + poppler (pdf2image)
```

Then:

```bash
uv sync
```

## Usage

```bash
# Full prep: cover + interior, converted to PDF/X-1a
uv run pod-prep "data/inputs/MyBook.pdf" \
    --trim 7x10 \
    --cover-template "data/inputs/ColorPF__7x10.pdf" \
    --spine 0.083 --bleed 0.125 \
    --out-dir data/outputs --pdfx

# Place an already-made cover spread onto a template
uv run cover-place "data/inputs/MyCover.pdf" \
    --template "data/inputs/ColorPF__7x10.pdf" \
    --prefix MyBook_7x10 --pdfx
```

Source/template/output paths are all command arguments — nothing is hardcoded. Lint with
`uv run ruff check .`.
