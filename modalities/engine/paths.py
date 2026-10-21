"""Paths for the isolated v4 scaffold.

Nothing here executes the pipeline or writes generated outputs. The paths are
kept in one place so a future runner cannot accidentally target v3 artifacts.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "specs"
OUTPUTS = ROOT / "outputs"
REPORTS = ROOT / "reports"

