"""DriveThruRPG print-on-demand PDF prep tools."""

from pathlib import Path

# Repo root: src/print_tools/__init__.py -> src -> <app root>
APP_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = APP_ROOT / "data"
INPUTS_DIR = DATA_DIR / "inputs"
OUTPUTS_DIR = DATA_DIR / "outputs"
