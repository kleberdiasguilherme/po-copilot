import sys
from pathlib import Path

# The package is not installed: tests import it from apps/mcp.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
