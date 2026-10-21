import sys
from pathlib import Path

# Make `camera_agent` importable when pytest runs from this folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
