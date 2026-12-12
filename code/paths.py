"""paths.py - where the repository keeps its data and its outputs (relative to this folder, so the repository runs from any place)."""
from pathlib import Path

CODE = Path(__file__).resolve().parent                 # code/
ROOT = CODE.parent                                     # the repository
DATA = ROOT / "data" if (ROOT / "data").exists() else CODE / "inputs"     # data/ (inputs/ beside the code in older layouts)
OUTPUTS = ROOT / "outputs"
