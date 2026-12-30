# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Prepares a single source PDF into DriveThruRPG print-on-demand submission files: a cover PDF
placed on a DriveThruRPG cover template, and an interior PDF scaled to trim + bleed. Small,
CLI-driven Python project — no server, no tests currently in the repo.

## Commands

```bash
uv sync                      # install deps (also needs system: brew install ghostscript poppler)
uv run ruff check .          # lint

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

`make test` from the workspace root runs `tests/`, which covers the page-size math. Checking real
output is manual: run the CLI against a PDF in `data/inputs/` and inspect the output in
`data/outputs/` (e.g. open in a PDF viewer, check page sizes match trim+bleed math).

`gs` (Ghostscript) and `pdftoppm`/poppler are shelled out to via `subprocess`/`pdf2image` — not
pip-installable, must be present on PATH.

## Architecture

Two CLI entry points (`pyproject.toml` `[project.scripts]`), both standalone scripts with their
own copies of shared helpers (`pts()`, `detect_bleed_zone()`, `convert_to_pdfx()`) rather than a
shared module — keep that duplication in mind when fixing a bug in one; check the other.

- **`pod_prep.py`** (`pod-prep`) — the full pipeline. Takes one source PDF where page 1 is the
  front cover, the last page is the back cover, and everything between is interior content.
  - `make_cover()`: composites front + back cover pages onto a DriveThruRPG template at the
    detected bleed zone, with a black fill under the spine/gutter area.
  - `make_interior()`: strips first/last page, scales all remaining pages to trim+bleed, writes
    them as a new PDF.
  - `_make_cover_standalone()`: fallback used when no `--cover-template` is given — just bleeds
    the cover page on all 4 sides without any template overlay.
  - `convert_to_pdfx()`: shells out to Ghostscript with `PDFX1a_def.ps` to produce PDF/X-1a CMYK
    output (DriveThruRPG's required submission format).

- **`cover_place.py`** (`cover-place`) — narrower tool: takes an already-composited cover spread
  (front+spine+back as one page) and places it onto a template's bleed zone. Includes
  `prepend_white_backing()`, which injects an opaque CMYK-white rectangle under the page content
  before compositing — source covers sometimes have transparent/masked regions that would
  otherwise let the template's guide copy show through.

### Key geometry concepts

- **Bleed zone auto-detection** (`detect_bleed_zone()`, duplicated in both files): DriveThruRPG
  templates mark the printable area with a light-blue rectangle. Both scripts rasterize the
  template PDF via `pdf2image`, find blue pixels by RGB threshold, and derive the bleed-zone
  bounding box in PDF points. This is why poppler is a hard dependency — it's not just a
  nice-to-have.
- **Coordinate system**: all placement math works in PDF points (`pts()` converts inches → points,
  72 pt/inch), origin bottom-left. Page transforms are built as `pypdf.Transformation` CTMs
  (scale + translate) derived from each source page's `trimbox`.
- **Cover layout**: front cover sits at `fold_x = bx0 + bleed + trim_width + spine`; back cover
  sits at the bleed zone's left edge (`bx0`); spine is filled with a solid black rectangle
  underneath both. Bleed is only added on the outer edges — never on the spine side.
- **Interior page sizing**: every interior page becomes `(trim_w + bleed) × (trim_h + 2*bleed)` —
  bleed on right/top/bottom, none on the spine-side (left) edge.

### PDF/X-1a conversion

`PDFX1a_def.ps` is a Ghostscript PDF/X-1a definition file loaded from next to the calling module
(`Path(__file__).parent`) — both `pod_prep.py` and `cover_place.py` depend on it being colocated.
Conversion forces CMYK, disables transparency, and writes back over the original file via a
`.tmp.pdf` intermediate.

## Conventions

- Source/template/output paths are always CLI arguments — nothing is hardcoded to a specific book
  or template.
- `data/inputs/` holds DriveThruRPG cover templates (`ColorPF__*.pdf`) and source PDFs;
  `data/outputs/` is gitignored (generated).
- `ruff` config: `E501` (line length) is intentionally not enforced as a lint error — long
  geometry/data literals are left to the formatter. Selected rules: `E4, E7, E9, F, I, UP, B`.
