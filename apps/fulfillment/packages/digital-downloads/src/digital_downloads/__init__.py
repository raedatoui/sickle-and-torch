"""Digital deliverable bundling + GCS delivery for the Sickle & Torch Kickstarter."""

from pathlib import Path

# Repo root: src/digital_downloads/__init__.py -> src -> <app root>
APP_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = APP_ROOT / "data"
INPUTS_DIR = DATA_DIR / "inputs"
OUTPUTS_DIR = DATA_DIR / "outputs"
