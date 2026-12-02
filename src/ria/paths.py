"""Repository paths. Everything is resolved from the repository root."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
DATA_DIR = REPO_ROOT / "data"
INPUTS_DIR = DATA_DIR / "inputs"
REFERENCE_DIR = DATA_DIR / "reference"
CBA_PARAMS_DIR = DATA_DIR / "cost_benefit" / "parameters"
OUTPUT_DIR = REPO_ROOT / "outputs" / "ria"
