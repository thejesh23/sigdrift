import sys
from pathlib import Path

# Make tests/sample_pkg importable as the "documented" package.
sys.path.insert(0, str(Path(__file__).parent))
